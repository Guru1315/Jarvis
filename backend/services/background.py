"""Work for quiet moments: notes on long conversations, and preparing new documents.

The computer can only do one heavy thing at a time, so whatever you ask always goes first.
"""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable
from contextlib import asynccontextmanager

from backend.errors import JarvisError
from backend.services.document_indexer import DocumentIndexer
from backend.services.note_keeper import NoteKeeper

logger = logging.getLogger(__name__)

# For example if Ollama is not running, or its search model is not installed yet.
TRY_AGAIN_SECONDS = 60


class BackgroundWork:
    def __init__(self, notes: NoteKeeper, indexer: DocumentIndexer) -> None:
        self._notes = notes
        self._indexer = indexer
        self._conversation_id: str | None = None  # It may have become too long.
        self._task: asyncio.Task[None] | None = None
        self._timer: asyncio.TimerHandle | None = None
        self._holds = 0
        self._last_problem = ""
        self._closed = False

    def start(self, conversation_id: str | None = None) -> None:
        """Do what there is to do, as soon as nothing more important is going on."""
        self._conversation_id = conversation_id or self._conversation_id
        if self._closed or self._holds or (self._task and not self._task.done()):
            return
        self._task = asyncio.create_task(self._run())

    @asynccontextmanager
    async def on_hold(self) -> AsyncIterator[None]:
        """Stop at once, and go on afterwards."""
        self._holds += 1
        try:
            await self._cancel()
            yield
        finally:
            self._holds -= 1
            self.start()

    async def step_aside(self, seconds: float) -> None:
        """Stop, because a message is probably on its way. Go on if it does not come."""
        await self._cancel()
        self._start_in(seconds)

    async def close(self) -> None:
        self._closed = True
        if self._timer:
            self._timer.cancel()
        await self._cancel()

    def _start_in(self, seconds: float) -> None:
        if self._timer:
            self._timer.cancel()
        self._timer = asyncio.get_running_loop().call_later(seconds, self.start)

    async def _cancel(self) -> None:
        task, self._task = self._task, None
        if task and not task.done():
            task.cancel()
            await asyncio.wait([task])

    async def _run(self) -> None:
        conversation_id, self._conversation_id = self._conversation_id, None
        if conversation_id:
            try:
                await self._try(self._notes.take_notes(conversation_id))
            except asyncio.CancelledError:
                self._conversation_id = self._conversation_id or conversation_id
                raise
        await self._try(self._indexer.run())

    async def _try(self, work: Awaitable[None]) -> None:
        try:
            await work
            self._last_problem = ""
        except JarvisError as error:
            # Not worth disturbing anyone, and not worth more than one line in the log.
            problem = type(error).__name__
            if problem != self._last_problem:
                logger.warning("Background work has to wait: %s", problem)
            self._last_problem = problem
            self._start_in(TRY_AGAIN_SECONDS)
        except Exception:
            logger.exception("Unexpected error in background work")
