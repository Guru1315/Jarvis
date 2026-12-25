"""What a conversation is made of."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from backend.models.action import Action
from backend.models.document import Passage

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
    # The passages from documents that say the same as this reply.
    sources: tuple[Passage, ...] = ()
    # What JARVIS prepared for you to approve.
    actions: tuple[Action, ...] = ()

    @property
    def for_model(self) -> str:
        """What the model reads. Without the drafts, it would claim to have sent them."""
        return "\n\n".join([self.content, *(action.for_model() for action in self.actions)])


@dataclass(frozen=True)
class ConversationSummary:
    """One line in the history."""

    id: str
    title: str
    updated_at: datetime


@dataclass
class Conversation:
    id: str
    created_at: datetime = field(default_factory=_now)
    updated_at: datetime = field(default_factory=_now)
    messages: list[Message] = field(default_factory=list)
    # Index of the oldest message the model still sees. Older ones are kept, not sent.
    context_start: int = 0
    # JARVIS's own notes on the messages before context_start.
    notes: str = ""
    # The documents this conversation is about.
    document_ids: list[int] = field(default_factory=list)

    @property
    def title(self) -> str:
        """The first question, shortened to fit one line."""
        text = " ".join(self.messages[0].content.split()) if self.messages else ""
        return text if len(text) <= TITLE_LENGTH else text[: TITLE_LENGTH - 1].rstrip() + "…"
