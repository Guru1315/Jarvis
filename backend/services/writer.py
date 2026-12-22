"""Gets text out of the model, in the way that suits each kind of model."""

import logging
from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import Any

from backend.config.prompts import QUICK_REPLY_THOUGHT
from backend.config.settings import Settings
from backend.services.ollama_client import ChatChunk, OllamaClient, ThinkingSupport

logger = logging.getLogger(__name__)

# If the model starts reasoning again after a finished thought, stop it after this
# many tokens and hand it back as finished too. After the last try, let it run.
REOPENED_THOUGHT_TOKENS = 24
ANSWER_TRIES = 3


class Writer:
    def __init__(self, settings: Settings, ollama: OllamaClient) -> None:
        self._settings = settings
        self._ollama = ollama

    async def thinking_support(self) -> ThinkingSupport:
        """Also a quick check that Ollama is running and has the model."""
        return await self._ollama.thinking_support(self._settings.model)

    async def write(
        self, messages: list[dict[str, str]], support: ThinkingSupport, think: bool, max_tokens: int
    ) -> AsyncIterator[ChatChunk]:
        """Yield the answer piece by piece. How to ask depends on what the model supports."""
        if think:
            stream = self._think_then_answer(messages, max_tokens)
        elif support.can_enable and not support.can_disable:
            stream = self._answer_after(QUICK_REPLY_THOUGHT, messages, max_tokens)
        else:
            # Models without a thinking mode reject the option, so only send it if known.
            options = {"think": False} if support.can_enable else {}
            stream = self._ask(messages, max_tokens, **options)
        async with aclosing(stream):
            async for chunk in stream:
                yield chunk

    async def _think_then_answer(
        self, messages: list[dict[str, str]], max_tokens: int
    ) -> AsyncIterator[ChatChunk]:
        """Let the model reason, but only up to a limit, and then make it answer."""
        limit = self._settings.think_tokens
        thinking = ""
        pieces = 0
        answering = False
        async with aclosing(self._ask(messages, limit + max_tokens, think=True)) as chunks:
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
        async with aclosing(self._answer_after(thought, messages, max_tokens)) as chunks:
            async for chunk in chunks:
                yield chunk

    async def _answer_after(
        self, thought: str, messages: list[dict[str, str]], max_tokens: int
    ) -> AsyncIterator[ChatChunk]:
        """Continue from a finished thought, so the model goes straight to its answer."""
        for attempt in range(1, ANSWER_TRIES + 1):
            # The line breaks match the layout the model was trained on. Without them it
            # often ignores the finished thought and starts reasoning again.
            started_reply = {"role": "assistant", "content": "\n", "thinking": f"\n{thought}\n"}
            reopened = ""
            pieces = 0
            answering = False
            chunks = self._ask([*messages, started_reply], max_tokens, think=True)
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
