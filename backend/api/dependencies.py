"""Gives route functions the shared objects that main.py creates at startup."""

from typing import Annotated

from fastapi import Depends, Request

from backend.config.settings import Settings
from backend.database.conversation_store import ConversationStore
from backend.services.access import Access
from backend.services.actions import ActionService
from backend.services.background import BackgroundWork
from backend.services.chat_service import ChatService
from backend.services.documents import DocumentService
from backend.services.memory import MemoryService
from backend.services.ollama_client import OllamaClient
from backend.services.speech import SpeechRecognizer


def _settings(request: Request) -> Settings:
    return request.app.state.settings


def _ollama(request: Request) -> OllamaClient:
    return request.app.state.ollama


def _store(request: Request) -> ConversationStore:
    return request.app.state.store


def _memory(request: Request) -> MemoryService:
    return request.app.state.memory


def _chat_service(request: Request) -> ChatService:
    return request.app.state.chat_service


def _background(request: Request) -> BackgroundWork:
    return request.app.state.background


def _documents(request: Request) -> DocumentService:
    return request.app.state.documents


def _actions(request: Request) -> ActionService:
    return request.app.state.actions


def _access(request: Request) -> Access:
    return request.app.state.access


def _speech(request: Request) -> SpeechRecognizer:
    return request.app.state.speech


AccessDep = Annotated[Access, Depends(_access)]
SettingsDep = Annotated[Settings, Depends(_settings)]
OllamaDep = Annotated[OllamaClient, Depends(_ollama)]
StoreDep = Annotated[ConversationStore, Depends(_store)]
MemoryDep = Annotated[MemoryService, Depends(_memory)]
ChatServiceDep = Annotated[ChatService, Depends(_chat_service)]
BackgroundDep = Annotated[BackgroundWork, Depends(_background)]
DocumentsDep = Annotated[DocumentService, Depends(_documents)]
ActionsDep = Annotated[ActionService, Depends(_actions)]
SpeechDep = Annotated[SpeechRecognizer, Depends(_speech)]
