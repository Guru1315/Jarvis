"""Prepares new documents for the search by meaning, a few passages at a time."""

import logging
import time

from backend.config.settings import Settings
from backend.database.document_store import DocumentStore
from backend.services.document_search import to_bytes
from backend.services.ollama_client import OllamaClient

logger = logging.getLogger(__name__)

# About a second of work. A new message never has to wait longer than this.
PASSAGES_AT_ONCE = 16


class DocumentIndexer:
    def __init__(self, settings: Settings, store: DocumentStore, ollama: OllamaClient) -> None:
        self._settings = settings
        self._store = store
        self._ollama = ollama

    async def run(self) -> None:
        """Work until nothing is left. What is done is saved, so it can stop at any time."""
        started = time.perf_counter()
        done = 0
        while waiting := self._store.without_vector(PASSAGES_AT_ONCE):
            ids, texts = zip(*waiting, strict=True)
            vectors = await self._ollama.embed(
                self._settings.search_model, list(texts), self._settings.keep_alive
            )
            self._store.save_vectors(zip(ids, map(to_bytes, vectors), strict=True))
            done += len(ids)
        if done:
            logger.info("Prepared %d passages in %.1fs", done, time.perf_counter() - started)
