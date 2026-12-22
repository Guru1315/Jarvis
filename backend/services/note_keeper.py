"""Keeps notes on long conversations, so that JARVIS does not forget how they began.

The model can only read a limited amount. When a conversation gets close to that limit,
JARVIS writes short notes on it, and from then on sends the notes instead of the oldest
messages. That takes a minute or two on a CPU, so it happens in the background after a reply,
while you read. A new message always goes first: it stops the notes at once.
"""

import asyncio
import logging
import time
from contextlib import aclosing

from backend.config.prompts import NOTES_REQUEST
from backend.config.settings import Settings
from backend.database.conversation_store import ConversationStore
from backend.errors import JarvisError
from backend.services.context import ContextBuilder, first_visible_message
from backend.services.writer import Writer

logger = logging.getLogger(__name__)

# Begin before the history is really full, to be done before the space is needed.
START_WHEN_FULL = 0.75


class NoteKeeper:
    def __init__(
        self,
        settings: Settings,
        store: ConversationStore,
        context: ContextBuilder,
        writer: Writer,
    ) -> None:
        self._settings = settings
        self._store = store
        self._context = context
        self._writer = writer
        self._task: asyncio.Task[None] | None = None

    def start(self, conversation_id: str) -> None:
        """Take notes in the background if this conversation needs them."""
        self._task = asyncio.create_task(self._run(conversation_id))

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task and not task.done():
            task.cancel()
            await asyncio.wait([task])

    async def _run(self, conversation_id: str) -> None:
        try:
            await self._take_notes(conversation_id)
        except JarvisError as error:
            # Not worth disturbing anyone. The next reply is a new chance.
            logger.warning("Could not take notes: %s", type(error).__name__)
        except Exception:
            logger.exception("Unexpected error while taking notes")

    async def _take_notes(self, conversation_id: str) -> None:
        conversation = self._store.get(conversation_id)
        room = self._context.room_for_history(conversation.notes, NOTES_REQUEST, think=True)
        new_start = first_visible_message(
            conversation.messages, conversation.context_start, int(room * START_WHEN_FULL)
        )
        if new_start == conversation.context_start:
            return  # Everything still fits.

        started = time.perf_counter()
        support = await self._writer.thinking_support()
        # Ask right after the messages the model has just read. It still has those in its
        # cache, so it can start writing within seconds.
        messages = self._context.build(conversation, NOTES_REQUEST)
        notes = ""
        cut_off = False
        writing = self._writer.write(messages, support, False, self._settings.notes_tokens)
        async with aclosing(writing) as chunks:
            async for chunk in chunks:
                notes += chunk.content
                cut_off = cut_off or chunk.done_reason == "length"
        if cut_off:
            notes = notes.rpartition("\n")[0]  # The last line is not complete.
        if not notes.strip():
            return
        self._store.save_notes(conversation_id, notes.strip(), new_start)
        logger.info("Took notes on a long conversation in %.1fs", time.perf_counter() - started)

        # The conversation now starts differently, so the model has to read it again. Do that
        # now, by asking for a single token, instead of when you send the next message.
        messages = self._context.build(self._store.get(conversation_id), "Hello")
        async with aclosing(self._writer.write(messages, support, False, 1)) as chunks:
            async for _ in chunks:
                pass
