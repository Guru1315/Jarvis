"""The heart of JARVIS: turns a message into a reply and remembers both."""

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Callable
from contextlib import aclosing
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from backend.config.prompts import QUICK_REPLY_THOUGHT, system_prompt
from backend.config.settings import Settings
from backend.database.conversation_store import InMemoryConversationStore
from backend.errors import ConversationBusy, MessageTooLong, OllamaFailed
from backend.models.conversation import Conversation
from backend.models.schemas import ChatRequest, ChatResponse, ReplyStats
from backend.services.context import estimate_tokens, first_visible_message
from backend.services.ollama_client import ChatChunk, OllamaClient, ThinkingSupport

logger = logging.getLogger(__name__)

# If the model starts reasoning again after a finished thought, stop it after this
# many tokens and hand it back as finished too. After the last try, let it run.
REOPENED_THOUGHT_TOKENS = 24
ANSWER_TRIES = 3


@dataclass(frozen=True)
class Turn:
    """A checked request that is ready to be answered."""

    conversation: Conversation
    question: str
    think: bool
    support: ThinkingSupport


@dataclass(frozen=True)
class ReplyPart:
    """A piece of the reply as it is written, or the finished result."""

    kind: Literal["thinking", "token", "done"]
    text: str = ""
    response: ChatResponse | None = None


class ChatService:
    def __init__(
        self,
        settings: Settings,
        ollama: OllamaClient,
        store: InMemoryConversationStore,
        today: Callable[[], date] = date.today,
    ) -> None:
        self._settings = settings
        self._ollama = ollama
        self._store = store
        self._today = today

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
        if self._history_budget(request.message, request.think) < 0:
            raise MessageTooLong(
                "The message does not fit in the model's context window.",
                "Shorten it, send it in parts, or raise JARVIS_CONTEXT_TOKENS.",
            )
        conversation = (
            self._store.get(request.conversation_id) if request.conversation_id else None
        )
        if conversation:
            _refuse_if_busy(conversation)
        support = await self._ollama.thinking_support(settings.model)
        return Turn(
            conversation=conversation or self._store.create(),
            question=request.message,
            think=request.think and support.can_enable,
            support=support,
        )

    async def reply(self, turn: Turn) -> AsyncIterator[ReplyPart]:
        """Yield the reply as it is written, then save the turn.

        If the caller leaves part-way, which is how the Stop button works, the words written
        so far are saved. "Make that shorter" then still makes sense. If Ollama fails, nothing
        is saved and the same message can be sent again.
        """
        conversation = turn.conversation
        _refuse_if_busy(conversation)
        conversation.busy = True
        started = time.perf_counter()
        first_token_at: float | None = None
        answer = thinking = ""
        reply_tokens = 0
        last = ChatChunk()
        try:
            messages = self._build_messages(turn)
            history_messages = len(messages) - 2  # Without the instructions and question.
            async with aclosing(self._generate(messages, turn)) as chunks:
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
            conversation.busy = False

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
                stats=stats,
            ),
        )

    async def reply_in_full(self, turn: Turn) -> ChatResponse:
        async with aclosing(self.reply(turn)) as parts:
            async for part in parts:
                if part.response:
                    return part.response
        raise OllamaFailed("The model returned no reply.")

    def _history_budget(self, question: str, think: bool) -> int:
        instructions = system_prompt(self._today())
        used = estimate_tokens(instructions) + estimate_tokens(question)
        return self._settings.prompt_tokens(think) - used

    def _build_messages(self, turn: Turn) -> list[dict[str, str]]:
        conversation = turn.conversation
        conversation.context_start = first_visible_message(
            conversation.messages,
            conversation.context_start,
            self._history_budget(turn.question, turn.think),
        )
        return [
            {"role": "system", "content": system_prompt(self._today())},
            *(
                {"role": message.role, "content": message.content}
                for message in conversation.messages[conversation.context_start :]
            ),
            {"role": "user", "content": turn.question},
        ]

    async def _generate(
        self, messages: list[dict[str, str]], turn: Turn
    ) -> AsyncIterator[ChatChunk]:
        """Choose how to ask, depending on what the model supports."""
        if turn.think:
            stream = self._think_then_answer(messages)
        elif turn.support.can_enable and not turn.support.can_disable:
            stream = self._answer_after(QUICK_REPLY_THOUGHT, messages)
        else:
            # Models without a thinking mode reject the option, so only send it if known.
            options = {"think": False} if turn.support.can_enable else {}
            stream = self._ask(messages, self._settings.max_reply_tokens, **options)
        async with aclosing(stream):
            async for chunk in stream:
                yield chunk

    async def _think_then_answer(self, messages: list[dict[str, str]]) -> AsyncIterator[ChatChunk]:
        """Let the model reason, but only up to a limit, and then make it answer."""
        limit = self._settings.think_tokens
        thinking = ""
        pieces = 0
        answering = False
        total = limit + self._settings.max_reply_tokens
        async with aclosing(self._ask(messages, total, think=True)) as chunks:
            async for chunk in chunks:
                yield chunk
                answering = answering or bool(chunk.content.strip())
                if chunk.thinking:
                    thinking += chunk.thinking
                    pieces += 1  # Ollama sends about one token per piece.
                if pieces >= limit and not answering:
                    break
            else:
                return  # The model finished on its own.

        yield ChatChunk(done=True, reply_tokens=pieces)  # Count the reasoning in the stats.
        thought = f"{thinking.strip()}\n\n{QUICK_REPLY_THOUGHT}"
        async with aclosing(self._answer_after(thought, messages)) as chunks:
            async for chunk in chunks:
                yield chunk

    async def _answer_after(
        self, thought: str, messages: list[dict[str, str]]
    ) -> AsyncIterator[ChatChunk]:
        """Continue from a finished thought, so the model goes straight to its answer."""
        for attempt in range(1, ANSWER_TRIES + 1):
            # The line breaks match the layout the model was trained on. Without them it
            # often ignores the finished thought and starts reasoning again.
            started_reply = {"role": "assistant", "content": "\n", "thinking": f"\n{thought}\n"}
            reopened = ""
            pieces = 0
            answering = False
            chunks = self._ask(
                [*messages, started_reply], self._settings.max_reply_tokens, think=True
            )
            async with aclosing(chunks):
                async for chunk in chunks:
                    if not chunk.thinking:
                        answering = answering or bool(chunk.content.strip())
                        yield chunk
                        continue
                    reopened += chunk.thinking
                    pieces += 1
                    out_of_patience = pieces >= REOPENED_THOUGHT_TOKENS and not answering
                    if out_of_patience and attempt < ANSWER_TRIES:
                        break
                else:
                    return
            logger.info("The model started reasoning again, so its answer was requested again")
            yield ChatChunk(done=True, reply_tokens=pieces)
            thought = f"{thought}\n{reopened.strip()}\n\n{QUICK_REPLY_THOUGHT}"

    def _ask(
        self, messages: list[dict[str, str]], max_tokens: int, **options: Any
    ) -> AsyncIterator[ChatChunk]:
        return self._ollama.stream_chat(
            self._settings.model,
            {
                "messages": messages,
                "keep_alive": self._settings.keep_alive,
                "options": {
                    "num_ctx": self._settings.context_tokens,
                    "num_predict": max_tokens,
                },
                **options,
            },
        )


def _refuse_if_busy(conversation: Conversation) -> None:
    if conversation.busy:
        raise ConversationBusy(
            "JARVIS is still answering in this conversation.",
            "Wait for the reply to finish, then send the next message.",
        )
