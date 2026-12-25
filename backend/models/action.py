"""Something JARVIS can do once you have approved it."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, get_args

# The first three go through Activepieces. "computer" is sleep, restart or shutdown.
ActionKind = Literal["email", "event", "row", "computer"]
ACTION_KINDS: tuple[ActionKind, ...] = get_args(ActionKind)

# waiting:   a draft. Nothing has happened yet.
# sending:   you approved it, and it is on its way to Activepieces.
# done:      Activepieces confirmed it.
# failed:    it was not carried out. You can try again.
# unknown:   the connection broke at the wrong moment, so it may or may not have happened.
# discarded: you did not want it, or a changed draft took its place.
ActionStatus = Literal["waiting", "sending", "done", "failed", "unknown", "discarded"]


@dataclass(frozen=True)
class Draft:
    """What JARVIS proposes. Every field is text, as you see it, and may still be empty."""

    kind: ActionKind
    fields: dict[str, str]
    # Tokens the model wrote for it.
    tokens: int = 0


@dataclass(frozen=True)
class Action:
    id: int
    kind: ActionKind
    status: ActionStatus
    fields: dict[str, str] = field(default_factory=dict)
    # When the status last changed.
    changed_at: datetime | None = None
    # What went wrong, in words for you.
    problem: str = ""

    def for_model(self) -> str:
        """The draft and what became of it, so that you can go on talking about it."""
        status = {
            "waiting": "not carried out yet, the user has to press the button on the draft",
            "sending": "on its way",
            "done": "carried out, the user approved it",
            "failed": "failed, it was not carried out",
            "unknown": "unclear, it may or may not have been carried out",
            "discarded": "discarded, it was not carried out",
        }[self.status]
        name = {
            "email": "Email",
            "event": "Calendar event",
            "row": "Row for the sheet",
            "computer": "Command for the computer",
        }[self.kind]
        lines = [f"{key}: {value}" for key, value in self.fields.items() if value]
        return "\n".join([f"{name} ({status}):", *lines])
