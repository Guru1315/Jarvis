"""Builds the JARVIS web application."""

import logging
import mimetypes
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx2
from fastapi import FastAPI
from starlette.middleware.trustedhost import TrustedHostMiddleware

from backend import __version__
from backend.api import chat, conversations, health
from backend.api.error_handlers import add_error_handlers
from backend.api.security_headers import SecurityHeadersMiddleware
from backend.config.settings import PROJECT_ROOT, Settings
from backend.database.conversation_store import InMemoryConversationStore
from backend.services.chat_service import ChatService
from backend.services.ollama_client import OllamaClient

# Windows looks file types up in the registry, where other programs can change them.
# Browsers refuse to run scripts that arrive with the wrong type.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")


def create_app(
    settings: Settings | None = None,
    ollama_transport: httpx2.AsyncBaseTransport | None = None,
) -> FastAPI:
    """Create the app. Tests pass their own settings and a pretend Ollama."""
    settings = settings or Settings()
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("backend").setLevel(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # One shared client keeps its connection to Ollama open between requests.
        ollama = OllamaClient(settings.ollama_url, settings.timeout_seconds, ollama_transport)
        store = InMemoryConversationStore(settings.max_conversations)
        app.state.settings = settings
        app.state.ollama = ollama
        app.state.store = store
        app.state.chat_service = ChatService(settings, ollama, store)
        app.state.started_at = time.monotonic()
        yield
        await ollama.close()

    app = FastAPI(
        title="JARVIS",
        version=__version__,
        description="A personal AI assistant that runs on your own computer.",
        lifespan=lifespan,
    )
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)
    add_error_handlers(app)
    app.include_router(health.router)
    app.include_router(chat.router)
    app.include_router(conversations.router)
    app.frontend("/", directory=PROJECT_ROOT / "frontend", fallback=None)
    return app
