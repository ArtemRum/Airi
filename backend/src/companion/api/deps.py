"""Зависимости FastAPI: всё состояние приложения лежит в app.state."""

from fastapi import Request, WebSocket

from companion.core.config import Settings
from companion.db.session import Database
from companion.llm.protocol import LLMProvider
from companion.memory.events import MemoryEventBus
from companion.memory.protocol import MemoryEngine
from companion.memory.service import MemoryService
from companion.persona.events import PersonaEventBus
from companion.persona.service import PersonaService
from companion.resources.coordinator import ResourceCoordinator
from companion.services.chat import ChatService
from companion.services.profile import ProfileService
from companion.setup.service import SetupService
from companion.voice.manager import VoiceManager


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_database(request: Request) -> Database:
    return request.app.state.database


def get_provider(request: Request) -> LLMProvider:
    return request.app.state.provider


def get_chat_service(request: Request) -> ChatService:
    return request.app.state.chat_service


def get_ws_chat_service(websocket: WebSocket) -> ChatService:
    """В dependency WebSocket-роута Request не доступен, только WebSocket."""
    return websocket.app.state.chat_service


def get_voice_manager(request: Request) -> VoiceManager:
    return request.app.state.voice_manager


def get_ws_voice_manager(websocket: WebSocket) -> VoiceManager:
    return websocket.app.state.voice_manager


def get_profile_service(request: Request) -> ProfileService:
    return request.app.state.profile_service


def get_ws_profile_service(websocket: WebSocket) -> ProfileService:
    return websocket.app.state.profile_service


def get_database_from_request(request: Request) -> Database:
    return request.app.state.database


def get_memory_service(request: Request) -> MemoryService:
    return request.app.state.memory_service


def get_ws_memory_service(websocket: WebSocket) -> MemoryEngine:
    return websocket.app.state.memory_service


def get_memory_bus(request: Request) -> MemoryEventBus:
    return request.app.state.memory_event_bus


def get_ws_memory_bus(websocket: WebSocket) -> MemoryEventBus:
    return websocket.app.state.memory_event_bus


def get_persona_service(request: Request) -> PersonaService:
    return request.app.state.persona_service


def get_ws_persona_service(websocket: WebSocket) -> PersonaService:
    return websocket.app.state.persona_service


def get_ws_persona_bus(websocket: WebSocket) -> PersonaEventBus:
    return websocket.app.state.persona_event_bus


def get_setup_service(request: Request) -> SetupService:
    return request.app.state.setup_service


def get_resource_coordinator(request: Request) -> ResourceCoordinator | None:
    return getattr(request.app.state, "resource_coordinator", None)
