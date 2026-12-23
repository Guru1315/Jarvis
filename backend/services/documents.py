"""Takes in your PDFs. JARVIS keeps the text on this computer, and not the file itself."""

import asyncio
import hashlib
import logging
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor

from backend.config.settings import Settings
from backend.database.document_store import DocumentStore
from backend.models.document import Document
from backend.services.background import BackgroundWork
from backend.services.passages import cut_into_passages
from backend.services.pdf_reader import read_pages

logger = logging.getLogger(__name__)

_LONGEST_NAME = 120


class DocumentService:
    def __init__(
        self, settings: Settings, store: DocumentStore, background: BackgroundWork
    ) -> None:
        self._settings = settings
        self._store = store
        self._background = background
        # One worker: the PDF library cannot read two files at the same time.
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="documents")

    def all(self) -> list[Document]:
        return self._store.all()

    def get(self, document_ids: Sequence[int]) -> list[Document]:
        return [self._store.get(document_id) for document_id in dict.fromkeys(document_ids)]

    async def add(self, name: str, data: bytes) -> Document:
        """Read a PDF and save its text. The same file is not added twice.

        Questions work at once, by searching for words. The search by meaning follows in the
        background.
        """
        started = time.perf_counter()
        loop = asyncio.get_running_loop()
        fingerprint, pages, passages = await loop.run_in_executor(self._worker, self._read, data)
        if known := self._store.with_fingerprint(fingerprint):
            return known
        document = self._store.add(_one_line(name), pages, fingerprint, passages)
        # The name and the content are private: never log them.
        logger.info(
            "Added a document: %d pages, %d passages, %.1fs",
            document.pages, document.passages, time.perf_counter() - started,
        )  # fmt: skip
        self._background.start()
        return document

    def delete(self, document_id: int) -> None:
        self._store.delete(document_id)

    def close(self) -> None:
        self._worker.shutdown(wait=False, cancel_futures=True)

    def _read(self, data: bytes) -> tuple[str, int, list[tuple[int, str]]]:
        pages = read_pages(data, self._settings.max_document_pages)
        return hashlib.sha256(data).hexdigest(), len(pages), cut_into_passages(pages)


def _one_line(name: str) -> str:
    """A file name without its folder, or anything else that does not belong in one."""
    name = name.replace("\\", "/").rpartition("/")[2]
    name = " ".join("".join(c if c.isprintable() else " " for c in name).split())
    if len(name) > _LONGEST_NAME:
        name = f"{name[: _LONGEST_NAME - 5].rstrip()}….pdf"
    return name or "document.pdf"
