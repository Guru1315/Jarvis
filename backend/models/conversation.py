"""What a conversation is made of."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class Message:
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime = field(default_factory=_now)


@dataclass
class Conversation:
    id: str
    created_at: datetime = field(default_factory=_now)
    messages: list[Message] = field(default_factory=list)
    # Index of the oldest message the model still sees. Older ones are kept, not sent.
    context_start: int = 0
    # True while a reply is being written.
    busy: bool = False
