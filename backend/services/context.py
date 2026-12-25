"""Decide how much of a conversation the model gets to see.

A model remembers nothing between requests. It appears to remember because we send
the earlier messages again each time. Its context window is limited, so once a
conversation gets long, the oldest messages have to be left out.
"""

from collections.abc import Callable, Sequence
from datetime import date

from backend.config.prompts import system_prompt
from backend.config.settings import Settings
from backend.models.conversation import Conversation, Message
from backend.services.memory import MemoryService
from backend.services.tokens import estimate_tokens

MESSAGES_PER_TURN = 2


class ContextBuilder:
    """Puts together what the model reads: instructions, memory, history and the question."""

    def __init__(
        self,
        settings: Settings,
        memory: MemoryService,
        today: Callable[[], date] = date.today,
        controls_computer: bool = False,
    ) -> None:
        self._settings = settings
        self._memory = memory
        self._today = today
        self._controls_computer = controls_computer

    def room_for_history(self, notes: str, question: str, think: bool) -> int:
        """Tokens left for earlier messages. Less than zero if the question does not fit."""
        used = estimate_tokens(self._instructions(notes)) + estimate_tokens(question)
        return self._settings.prompt_tokens(think) - used

    def fit(self, conversation: Conversation, prompt: str, think: bool) -> list[dict[str, str]]:
        """What the model reads. Leaves out the oldest messages if they no longer fit."""
        conversation.context_start = first_visible_message(
            conversation.messages,
            conversation.context_start,
            self.room_for_history(conversation.notes, prompt, think),
        )
        return self.build(conversation, prompt)

    def build(self, conversation: Conversation, question: str) -> list[dict[str, str]]:
        return [
            {"role": "system", "content": self._instructions(conversation.notes)},
            *(
                {"role": message.role, "content": message.for_model}
                for message in conversation.messages[conversation.context_start :]
            ),
            {"role": "user", "content": question},
        ]

    def _instructions(self, notes: str) -> str:
        return system_prompt(
            self._today(),
            self._memory.preferences,
            self._memory.facts_for_model(),
            notes,
            tuple(self._settings.webhooks),
            self._controls_computer,
        )


def first_visible_message(messages: Sequence[Message], start: int, budget: int) -> int:
    """Return the index of the oldest message to send, moving on from `start` if needed.

    When the history no longer fits, this drops down to half the budget instead of
    removing just enough. Ollama only re-reads a prompt from the first change onwards.
    Trimming a little every time would change the beginning on every message and force
    a full re-read, which can take a minute on a CPU. Trimming a lot, rarely,
    keeps most replies fast.
    """
    used = sum(estimate_tokens(message.for_model) for message in messages[start:])
    if used <= budget:
        return start
    while start < len(messages) and used > budget // 2:
        for message in messages[start : start + MESSAGES_PER_TURN]:
            used -= estimate_tokens(message.for_model)
        start += MESSAGES_PER_TURN
    return min(start, len(messages))
