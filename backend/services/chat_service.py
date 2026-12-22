"""The heart of JARVIS: turns a message into a reply and remembers both."""

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from contextlib import aclosing
from dataclasses import dataclass
from typing import Literal

from backend.config.settings import Settings
from backend.database.conversation_store import ConversationStore
from backend.errors import ConversationBusy, MessageTooLong, OllamaFailed
from backend.models.memory import Memory
from backend.models.schemas import ChatRequest, ChatResponse, ReplyStats
from backend.services.context import ContextBuilder, first_visible_message
from backend.services.memory import MemoryService, fact_to_remember
from backend.services.note_keeper import NoteKeeper
from backend.services.ollama_client import ChatChunk, ThinkingSupport
from backend.services.writer import Writer

logger = logging.getLogger(__name__)

_SAVING_SECONDS = 3


@dataclass(frozen=True)
class Turn:
    """A checked request that is ready to be answered."""

    conversation_id: str
    question: str
    think: bool
    support: ThinkingSupport
    # A fact that this message asked JARVIS to remember, if it was new.
    saved_memory: Memory | None = None


@dataclass(frozen=True)
class ReplyPart:
    """A piece of the reply as it is written, or the finished result."""

    kind: Literal["memory", "thinking", "token", "done"]
    text: str = ""
    memory: Memory | None = None
    response: ChatResponse | None = None


class ChatService:
    def __init__(
        self,
        settings: Settings,
        store: ConversationStore,
        memory: MemoryService,
        context: ContextBuilder,
        writer: Writer,
        notes: NoteKeeper,
    ) -> None:
        self._settings = settings
        self._store = store
        self._memory = memory
        self._context = context
        self._writer = writer
        self._notes = notes
        # The conversations in which a reply is being written right now.
        self._answering: set[str] = set()

    async def prepare(self, request: ChatRequest) -> Turn:
        """Check everything that can go wrong before the reply starts.

        A streamed reply has already sent "200 OK" by the time the first word appears.
        Finding problems here means the caller still gets a proper HTTP error.
        """
        settings = self._settings
        if len(request.message) > settings.max_message_chars:
            raise MessageTooLong(
                f"The message has {len(request.message)} characters. "
                f"The limit is {settings.max_message_chars}.",
                "Shorten it, or send it in parts.",
            )
        conversation = (
            self._store.get(request.conversation_id) if request.conversation_id else None
        )
        notes = conversation.notes if conversation else ""
        if self._context.room_for_history(notes, request.message, request.think) < 0:
            raise MessageTooLong(
                "The message does not fit in the model's context window.",
                "Shorten it, send it in parts, or raise JARVIS_CONTEXT_TOKENS.",
            )
        if conversation:
            self._refuse_if_answering(conversation.id)
        fact = fact_to_remember(request.message)
        if fact:
            self._memory.check(fact)
        support = await self._writer.thinking_support()

        # Nothing is saved until every check has passed.
        saved, is_new = self._memory.remember(fact) if fact else (None, False)
        return Turn(
            conversation_id=(conversation or self._store.create()).id,
            question=request.message,
            think=request.think and support.can_enable,
            support=support,
            saved_memory=saved if is_new else None,
        )

    async def reply(self, turn: Turn) -> AsyncIterator[ReplyPart]:
        """Yield the reply as it is written, then save the turn.

        If the caller leaves part-way, which is how the Stop button works, the words written
        so far are saved. "Make that shorter" then still makes sense. If Ollama fails, nothing
        is saved and the same message can be sent again.
        """
        self._refuse_if_answering(turn.conversation_id)
        self._answering.add(turn.conversation_id)
        started = time.perf_counter()
        first_token_at: float | None = None
        answer = thinking = ""
        reply_tokens = 0
        last = ChatChunk()
        try:
            await self._notes.stop()  # The model can only do one thing at a time.
            if turn.saved_memory:
                yield ReplyPart("memory", memory=turn.saved_memory)
            # Read it now and not earlier: another reply may have just been added.
            conversation = self._store.get(turn.conversation_id)
            conversation.context_start = first_visible_message(
                conversation.messages,
                conversation.context_start,
                self._context.room_for_history(conversation.notes, turn.question, turn.think),
            )
            messages = self._context.build(conversation, turn.question)
            history_messages = len(messages) - 2  # Without the instructions and question.
            writing = self._writer.write(
                messages, turn.support, turn.think, self._settings.max_reply_tokens
            )
            async with aclosing(writing) as chunks:
                async for chunk in chunks:
                    if chunk.thinking:
                        thinking += chunk.thinking
                        yield ReplyPart("thinking", chunk.thinking)
                    # Models often start with blank lines. Skip them.
                    text = chunk.content if answer else chunk.content.lstrip()
                    if text:
                        first_token_at = first_token_at or time.perf_counter()
                        answer += text
                        yield ReplyPart("token", text)
                    if chunk.done:
                        reply_tokens += chunk.reply_tokens
                        last = chunk

            if not answer.strip():
                raise OllamaFailed("The model returned an empty reply.", "Try rephrasing.")
            self._store.add_turn(conversation, turn.question, answer.strip())
            self._notes.start(conversation.id)
        except (asyncio.CancelledError, GeneratorExit):
            if answer.strip():
                self._store.add_turn(conversation, turn.question, answer.strip(), stopped=True)
            logger.info("The caller left after %.1fs", time.perf_counter() - started)
            raise
        except Exception as error:
            # The question itself is private: never log it.
            logger.warning(
                "Reply stopped after %.1fs: %s", time.perf_counter() - started, type(error).__name__
            )
            raise
        finally:
            self._answering.discard(turn.conversation_id)

        stats = ReplyStats(
            seconds=round(time.perf_counter() - started, 2),
            first_token_seconds=round((first_token_at or started) - started, 2),
            reply_tokens=reply_tokens,
            history_messages=history_messages,
        )
        logger.info(
            "Reply done in %.1fs, first word after %.1fs, prompt %d tokens, reply %d tokens",
            stats.seconds, stats.first_token_seconds, last.prompt_tokens, reply_tokens,
        )  # fmt: skip
        yield ReplyPart(
            "done",
            response=ChatResponse(
                conversation_id=conversation.id,
                reply=answer.strip(),
                thinking=thinking.strip(),
                truncated=last.done_reason == "length",
                saved_memory=turn.saved_memory,
                stats=stats,
            ),
        )

    async def reply_in_full(self, turn: Turn) -> ChatResponse:
        async with aclosing(self.reply(turn)) as parts:
            async for part in parts:
                if part.response:
                    return part.response
        raise OllamaFailed("The model returned no reply.")

    async def finish(self) -> None:
        """Give replies that were just cancelled the time to save what was written."""
        give_up_at = time.monotonic() + _SAVING_SECONDS
        while self._answering and time.monotonic() < give_up_at:
            await asyncio.sleep(0.01)

    def _refuse_if_answering(self, conversation_id: str) -> None:
        if conversation_id in self._answering:
            raise ConversationBusy(
                "JARVIS is still answering in this conversation.",
                "Wait for the reply to finish, then send the next message.",
            )
