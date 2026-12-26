"""REST API для состояния, моделей и разговоров."""

import uuid
from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, Request, status

from companion.api.deps import get_database, get_provider, get_settings
from companion.core.config import Settings
from companion.db.repositories import MessageRepository, SessionRepository
from companion.db.session import Database
from companion.llm.protocol import LLMProvider
from companion.resources.coordinator import ResourceCoordinator
from companion.resources.models import ModelLifecycle
from companion.schemas.chat import (
    HealthResponse,
    LoadedOllamaModel,
    MessageRead,
    ModelInfo,
    ModelStatus,
    OllamaHealth,
    ResourceStatus,
    SessionCreate,
    SessionRead,
)

router = APIRouter(prefix="/api/v1")


@router.get("/health", response_model=HealthResponse)
async def health(
    request: Request,
    settings: Settings = Depends(get_settings),
    provider: LLMProvider = Depends(get_provider),
) -> HealthResponse:
    # Ollama может быть недоступна — backend при этом продолжает работать
    available = await provider.health_check()
    coordinator: ResourceCoordinator | None = getattr(
        request.app.state, "resource_coordinator", None
    )
    resources = (
        ResourceStatus(**asdict(coordinator.snapshot())) if coordinator is not None else None
    )
    lifecycle = getattr(request.app.state, "model_lifecycle", None)
    models = None
    if isinstance(lifecycle, ModelLifecycle):
        snapshot = lifecycle.status
        models = ModelStatus(
            ollama=[
                LoadedOllamaModel(
                    name=item.name,
                    size_mb=item.size_mb,
                    vram_mb=item.vram_mb,
                    expires_at=item.expires_at,
                )
                for item in snapshot.ollama
            ],
            qwen_loaded=snapshot.qwen.loaded,
            qwen_mode=snapshot.qwen.mode,
            unloads=snapshot.unloads,
        )
    return HealthResponse(
        ollama=OllamaHealth(available=available, base_url=settings.ollama_base_url),
        resources=resources,
        models=models,
    )


@router.get("/models", response_model=list[ModelInfo])
async def list_models(provider: LLMProvider = Depends(get_provider)) -> list[ModelInfo]:
    models = await provider.list_models()
    return [ModelInfo(**item) for item in models]


@router.get("/sessions", response_model=list[SessionRead])
async def list_sessions(database: Database = Depends(get_database)) -> list[SessionRead]:
    sessions = await SessionRepository(database).list_all()
    return [SessionRead.model_validate(item) for item in sessions]


@router.post("/sessions", response_model=SessionRead, status_code=status.HTTP_201_CREATED)
async def create_session(
    payload: SessionCreate | None = None,
    database: Database = Depends(get_database),
) -> SessionRead:
    obj = await SessionRepository(database).create(payload.title if payload else None)
    return SessionRead.model_validate(obj)


@router.get("/sessions/{session_id}/messages", response_model=list[MessageRead])
async def list_messages(
    session_id: uuid.UUID,
    database: Database = Depends(get_database),
) -> list[MessageRead]:
    messages = await MessageRepository(database).list_for_session(session_id)
    return [MessageRead.model_validate(item) for item in messages]


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_session(
    session_id: uuid.UUID,
    database: Database = Depends(get_database),
) -> None:
    deleted = await SessionRepository(database).delete(session_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Разговор не найден.")
