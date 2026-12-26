"""Точка входа FastAPI-приложения."""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from companion.api.memory_routes import router as memory_router
from companion.api.persona_routes import router as persona_router
from companion.api.profile_routes import router as profile_router
from companion.api.routes import router as api_router
from companion.api.security import LocalOnlyGuard
from companion.api.setup_routes import router as setup_router
from companion.api.voice_routes import router as voice_router
from companion.api.websocket import router as ws_router
from companion.core.config import Settings, get_settings
from companion.db.repositories import MessageRepository
from companion.db.session import Database
from companion.llm.ollama import OllamaProvider
from companion.llm.protocol import LLMError, LLMProvider, ModelNotFoundError, OllamaUnavailableError
from companion.memory.embeddings import OllamaEmbeddingProvider
from companion.memory.errors import MEMORY_ERROR_STATUS, MemoryError
from companion.memory.events import MemoryEventBus
from companion.memory.jobs import JobRunner
from companion.memory.service import MemoryService
from companion.memory.store import MemoryStore
from companion.persona.events import PersonaEventBus
from companion.persona.service import PersonaService
from companion.resources.coordinator import ResourceCoordinator
from companion.resources.models import ModelLifecycle
from companion.resources.system import LinuxProcessProbe
from companion.services.chat import ChatFlowError, ChatService, SessionNotFoundError
from companion.services.profile import ProfileService
from companion.setup.service import SetupService
from companion.voice.errors import VoiceError
from companion.voice.filler_preloader import IdleFillerPreloader
from companion.voice.manager import VoiceManager

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings

    database: Database = app.state.database or Database(settings.database_url)
    app.state.database = database
    await database.init()
    await MessageRepository(database).fail_stale_pending()

    provider = app.state.provider or OllamaProvider(
        settings.ollama_base_url,
        settings.ollama_timeout,
        health_timeout=settings.health_check_timeout,
        think=settings.ollama_think,
    )
    app.state.provider = provider

    coordinator = (
        ResourceCoordinator(
            settings,
            process_probe=(
                LinuxProcessProbe() if settings.resource_process_monitor_enabled else None
            ),
        )
        if settings.resource_coordinator_enabled
        else None
    )
    app.state.resource_coordinator = coordinator

    persona_bus = PersonaEventBus()
    app.state.persona_event_bus = persona_bus
    persona_service = PersonaService(database, settings, bus=persona_bus)
    await persona_service.initialize()
    app.state.persona_service = persona_service

    profile_service = ProfileService(
        database, settings, on_updated=persona_service.sync_from_profile
    )
    app.state.profile_service = profile_service

    setup_service = SetupService(database, persona_service, bus=persona_bus)
    app.state.setup_service = setup_service

    bus = MemoryEventBus()
    app.state.memory_event_bus = bus
    embeddings = OllamaEmbeddingProvider(settings)
    app.state.embeddings = embeddings
    memory_service = MemoryService(database, settings, provider, embeddings=embeddings, bus=bus)
    app.state.memory_service = memory_service

    # Первоначальная индексация существующих воспоминаний: только недостающие
    # или устаревшие индексы, в отдельной задаче, не блокируя запуск Backend.
    backfill_task: asyncio.Task[None] | None = None
    if (
        settings.memory_enabled
        and settings.memory_embedding_enabled
        and settings.memory_embedding_model.strip()
    ):

        async def _startup_backfill() -> None:
            try:
                stats = await memory_service.backfill_missing_indexes()
                if stats.get("queued") or stats.get("fts_rebuilt"):
                    logger.info("Backfill индексов памяти: %s", stats)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("Не удалось выполнить backfill индексов памяти", exc_info=True)

        backfill_task = asyncio.create_task(_startup_backfill())
    app.state.memory_backfill_task = backfill_task

    app.state.chat_service = ChatService(
        database,
        provider,
        settings,
        profile_service,
        memory=memory_service if settings.memory_enabled else None,
        persona=persona_service,
        coordinator=coordinator,
    )

    job_store = MemoryStore(database, max_attempts=settings.memory_job_max_attempts)
    job_runner = JobRunner(
        job_store,
        settings,
        {
            "extract_turn": lambda payload: memory_service.process_turn(
                uuid.UUID(payload["turn_id"]), payload.get("model") or None
            ),
            "embed_item": lambda payload: memory_service.index_item(uuid.UUID(payload["item_id"])),
            "consolidate": lambda _payload: memory_service.consolidate(),
            "prospective_check": lambda _payload: memory_service.check_prospective(),
        },
        coordinator=coordinator,
    )
    job_task = asyncio.create_task(job_runner.run()) if settings.memory_job_enabled else None
    app.state.memory_job_task = job_task

    async def _has_pending_jobs() -> bool:
        return bool(await job_store.runnable_kinds())

    model_lifecycle: ModelLifecycle | None = app.state.model_lifecycle or (
        ModelLifecycle(
            settings,
            coordinator,
            pending_jobs=_has_pending_jobs if settings.memory_job_enabled else None,
        )
        if coordinator is not None and settings.resource_model_lifecycle_enabled
        else None
    )
    app.state.model_lifecycle = model_lifecycle
    model_task = asyncio.create_task(model_lifecycle.run()) if model_lifecycle else None
    app.state.model_task = model_task

    voice_manager: VoiceManager = app.state.voice_manager or VoiceManager(settings, coordinator)
    app.state.voice_manager = voice_manager
    preloader = IdleFillerPreloader(voice_manager, coordinator)
    preloader_task = asyncio.create_task(preloader.run())
    app.state.filler_preloader_task = preloader_task

    try:
        yield
    finally:
        tasks = (model_task, preloader_task, job_task, backfill_task)
        for task in tasks:
            if task is not None:
                task.cancel()
        await asyncio.gather(
            *[task for task in tasks if task is not None],
            return_exceptions=True,
        )
        if model_lifecycle is not None:
            await model_lifecycle.aclose()
        await voice_manager.aclose()
        await embeddings.aclose()
        await provider.aclose()
        await database.close()


def create_app(
    settings: Settings | None = None,
    *,
    database: Database | None = None,
    provider: LLMProvider | None = None,
    voice_manager: VoiceManager | None = None,
    model_lifecycle: ModelLifecycle | None = None,
) -> FastAPI:
    """Фабрика приложения: позволяет подменять БД и провайдера в тестах."""
    settings = settings or get_settings()

    app = FastAPI(title="Airi Companion API", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.database = database
    app.state.provider = provider
    app.state.voice_manager = voice_manager
    app.state.model_lifecycle = model_lifecycle

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type"],
    )

    # Добавляется последним, значит выполняется первым.
    app.add_middleware(
        LocalOnlyGuard, hosts=settings.allowed_hosts, origins=settings.cors_origins
    )

    app.include_router(api_router)
    app.include_router(profile_router)
    app.include_router(memory_router)
    app.include_router(persona_router)
    app.include_router(setup_router)
    app.include_router(voice_router)
    app.include_router(ws_router)

    @app.exception_handler(ModelNotFoundError)
    async def model_not_found(_request: Request, exc: ModelNotFoundError) -> JSONResponse:
        return JSONResponse(
            status_code=404,
            content={"detail": {"code": exc.code, "message": exc.message}},
        )

    @app.exception_handler(OllamaUnavailableError)
    async def ollama_unavailable(_request: Request, exc: OllamaUnavailableError) -> JSONResponse:
        return JSONResponse(
            status_code=503,
            content={"detail": {"code": exc.code, "message": exc.message}},
        )

    @app.exception_handler(LLMError)
    async def llm_error(_request: Request, exc: LLMError) -> JSONResponse:
        return JSONResponse(
            status_code=502,
            content={"detail": {"code": exc.code, "message": exc.message}},
        )

    @app.exception_handler(SessionNotFoundError)
    async def session_not_found(_request: Request, exc: ChatFlowError) -> JSONResponse:
        return JSONResponse(
            status_code=404,
            content={"detail": {"code": exc.code, "message": str(exc)}},
        )

    @app.exception_handler(MemoryError)
    async def memory_error(_request: Request, exc: MemoryError) -> JSONResponse:
        return JSONResponse(
            status_code=MEMORY_ERROR_STATUS.get(exc.code, 400),
            content={"detail": {"code": exc.code, "message": exc.message}},
        )

    @app.exception_handler(VoiceError)
    async def voice_error(_request: Request, exc: VoiceError) -> JSONResponse:
        status_code = {
            "INVALID_AUDIO_FORMAT": 400,
            "AUDIO_TOO_LONG": 413,
            "AUDIO_TOO_LARGE": 413,
            "EMPTY_TRANSCRIPTION": 422,
            "STT_FAILED": 422,
        }.get(exc.code, 503)
        return JSONResponse(
            status_code=status_code,
            content={"detail": {"code": exc.code, "message": str(exc)}},
        )

    return app


app = create_app()
