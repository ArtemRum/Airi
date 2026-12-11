"""Точка входа FastAPI-приложения."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from companion.api.routes import router as api_router
from companion.api.websocket import router as ws_router
from companion.core.config import Settings, get_settings
from companion.db.session import Database
from companion.llm.ollama import OllamaProvider
from companion.llm.protocol import LLMError, LLMProvider, ModelNotFoundError, OllamaUnavailableError
from companion.services.chat import ChatFlowError, ChatService, SessionNotFoundError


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
    app.state.chat_service = ChatService(database, provider, settings)

    yield

    await provider.aclose()
    await database.close()


def create_app(
    settings: Settings | None = None,
    *,
    database: Database | None = None,
    provider: LLMProvider | None = None,
) -> FastAPI:
    """Фабрика приложения: позволяет подменять БД и провайдера в тестах."""
    settings = settings or get_settings()

    app = FastAPI(title="Airi Companion API", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.database = database
    app.state.provider = provider

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Content-Type"],
    )

    app.include_router(api_router)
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

    return app


app = create_app()
