"""Builds the JARVIS web application."""

import logging
import mimetypes
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from types import ModuleType

import httpx2
from fastapi import FastAPI

from backend import __version__
from backend.api import access, actions, chat, conversations, documents, health, memory, speech
from backend.api.error_handlers import add_error_handlers
from backend.api.guard import Guard
from backend.api.security_headers import SecurityHeadersMiddleware
from backend.config.settings import PROJECT_ROOT, Settings
from backend.database.access_store import AccessStore
from backend.database.action_store import ActionStore
from backend.database.conversation_store import ConversationStore
from backend.database.database import Database
from backend.database.document_store import DocumentStore
from backend.database.memory_store import MemoryStore
from backend.services.access import Access
from backend.services.actions import ActionService
from backend.services.activepieces import Activepieces
from backend.services.background import BackgroundWork
from backend.services.chat_service import ChatService
from backend.services.computer import Computer
from backend.services.context import ContextBuilder
from backend.services.document_indexer import DocumentIndexer
from backend.services.document_search import DocumentSearch
from backend.services.documents import DocumentService
from backend.services.drafter import Drafter
from backend.services.memory import MemoryService
from backend.services.note_keeper import NoteKeeper
from backend.services.ollama_client import OllamaClient
from backend.services.overview import Overview
from backend.services.speech import Listen, SpeechRecognizer, load_model
from backend.services.writer import Writer

# Windows looks file types up in the registry, where other programs can change them.
# Browsers refuse to run scripts that arrive with the wrong type.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("application/manifest+json", ".webmanifest")


def create_app(
    settings: Settings | None = None,
    ollama_transport: httpx2.AsyncBaseTransport | None = None,
    load_speech_model: Callable[[Path, int], Listen] = load_model,
    activepieces_transport: httpx2.AsyncBaseTransport | None = None,
    operating_system: ModuleType | None = None,
) -> FastAPI:
    """Create the app. Tests pass their own settings and pretend versions of everything outside."""
    settings = settings or Settings()
    logging.getLogger("backend").setLevel(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        database = Database(settings.database)
        # One shared client keeps its connection to Ollama open between requests.
        ollama = OllamaClient(settings.ollama_url, settings.timeout_seconds, ollama_transport)
        store = ConversationStore(database)
        memories = MemoryService(settings, MemoryStore(database))
        computer = Computer(settings, operating_system)
        context = ContextBuilder(settings, memories, controls_computer=computer.ready)
        writer = Writer(settings, ollama)
        activepieces = Activepieces(
            settings.webhook_secret.get_secret_value(), activepieces_transport
        )
        document_store = DocumentStore(database, settings.search_model)
        background = BackgroundWork(
            NoteKeeper(settings, store, context, writer),
            DocumentIndexer(settings, document_store, ollama),
        )
        document_service = DocumentService(settings, document_store, background)
        app.state.settings = settings
        app.state.access = Access(settings, AccessStore(database))
        app.state.ollama = ollama
        app.state.database = database
        app.state.store = store
        app.state.memory = memories
        app.state.background = background
        app.state.documents = document_service
        app.state.actions = ActionService(settings, ActionStore(database), activepieces, computer)
        app.state.chat_service = ChatService(
            settings,
            store,
            memories,
            context,
            writer,
            document_service,
            DocumentSearch(settings, document_store, ollama),
            Overview(settings, document_store, writer),
            Drafter(settings, context, memories, writer),
            computer,
            background,
        )
        app.state.speech = SpeechRecognizer(
            settings.speech_model,
            settings.speech_threads,
            settings.speech_keep_loaded_seconds,
            load_speech_model,
        )
        app.state.started_at = time.monotonic()
        background.start()  # Go on with documents that were not finished last time.
        try:
            yield
        finally:
            app.state.speech.close()
            computer.close()
            await app.state.chat_service.finish()
            await background.close()
            document_service.close()
            await ollama.close()
            await activepieces.close()
            database.close()

    app = FastAPI(
        title="JARVIS",
        version=__version__,
        description="A personal AI assistant that runs on your own computer.",
        lifespan=lifespan,
    )
    app.add_middleware(Guard, settings=settings)
    app.add_middleware(SecurityHeadersMiddleware)  # Added last, so it also covers refusals.
    add_error_handlers(app)
    app.include_router(health.router)
    app.include_router(access.router)
    app.include_router(chat.router)
    app.include_router(conversations.router)
    app.include_router(memory.router)
    app.include_router(documents.router)
    app.include_router(actions.router)
    app.include_router(speech.router)
    app.frontend("/", directory=PROJECT_ROOT / "frontend", fallback=None)
    return app
