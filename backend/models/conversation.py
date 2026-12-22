"""What a conversation is made of."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

TITLE_LENGTH = 60


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class Message:
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime = field(default_factory=_now)
    # True for a reply that was stopped before it was finished.
    stopped: bool = False


@dataclass
class Conversation:
    id: str
    created_at: datetime = field(default_factory=_now)
    messages: list[Message] = field(default_factory=list)
    # Index of the oldest message the model still sees. Older ones are kept, not sent.
    context_start: int = 0
    # True while a reply is being written.
    busy: bool = False

    @property
    def title(self) -> str:
        """The first question, shortened to fit one line."""
        text = " ".join(self.messages[0].content.split()) if self.messages else ""
        return text if len(text) <= TITLE_LENGTH else text[: TITLE_LENGTH - 1].rstrip() + "…"

    @property
    def updated_at(self) -> datetime:
        return self.messages[-1].created_at if self.messages else self.created_at
