"""Gives route functions the shared objects that main.py creates at startup."""

from typing import Annotated

from fastapi import Depends, Request

from backend.config.settings import Settings
from backend.database.conversation_store import InMemoryConversationStore
from backend.services.chat_service import ChatService
from backend.services.ollama_client import OllamaClient


def _settings(request: Request) -> Settings:
    return request.app.state.settings


def _ollama(request: Request) -> OllamaClient:
    return request.app.state.ollama


def _store(request: Request) -> InMemoryConversationStore:
    return request.app.state.store


def _chat_service(request: Request) -> ChatService:
    return request.app.state.chat_service


SettingsDep = Annotated[Settings, Depends(_settings)]
OllamaDep = Annotated[OllamaClient, Depends(_ollama)]
StoreDep = Annotated[InMemoryConversationStore, Depends(_store)]
ChatServiceDep = Annotated[ChatService, Depends(_chat_service)]
