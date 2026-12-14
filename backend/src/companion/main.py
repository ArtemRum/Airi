"""Точка входа FastAPI-приложения."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from companion.api.profile_routes import router as profile_router
from companion.api.routes import router as api_router
from companion.api.voice_routes import router as voice_router
from companion.api.websocket import router as ws_router
from companion.core.config import Settings, get_settings
from companion.db.session import Database
from companion.llm.ollama import OllamaProvider
from companion.llm.protocol import LLMError, LLMProvider, ModelNotFoundError, OllamaUnavailableError
from companion.services.chat import ChatFlowError, ChatService, SessionNotFoundError
from companion.services.profile import ProfileService
from companion.voice.errors import VoiceError
from companion.voice.filler_preloader import IdleFillerPreloader
from companion.voice.manager import VoiceManager


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings

    database: Database = app.state.database or Database(settings.database_url)
    app.state.database = database
    await database.init()

    provider = app.state.provider or OllamaProvider(
        settings.ollama_base_url,
        settings.ollama_timeout,
        health_timeout=settings.health_check_timeout,
        think=settings.ollama_think,
    )
    app.state.provider = provider
    profile_service = ProfileService(database, settings)
    app.state.profile_service = profile_service
    app.state.chat_service = ChatService(database, provider, settings, profile_service)

    voice_manager: VoiceManager = app.state.voice_manager or VoiceManager(settings)
    app.state.voice_manager = voice_manager
    preloader = IdleFillerPreloader(voice_manager)
    preloader_task = asyncio.create_task(preloader.run())
    app.state.filler_preloader_task = preloader_task

    try:
        yield
    finally:
        preloader_task.cancel()
        await asyncio.gather(preloader_task, return_exceptions=True)
        await voice_manager.aclose()
    await provider.aclose()
    await database.close()


def create_app(
    settings: Settings | None = None,
    *,
    database: Database | None = None,
    provider: LLMProvider | None = None,
    voice_manager: VoiceManager | None = None,
) -> FastAPI:
    """Фабрика приложения: позволяет подменять БД и провайдера в тестах."""
    settings = settings or get_settings()

    app = FastAPI(title="Airi Companion API", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.database = database
    app.state.provider = provider
    app.state.voice_manager = voice_manager

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Content-Type"],
    )

    app.include_router(api_router)
    app.include_router(profile_router)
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
