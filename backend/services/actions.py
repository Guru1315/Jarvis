"""Carries out what you approved. Nothing else in JARVIS can start an action."""

import logging
import re
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

from backend.config.settings import Settings
from backend.database.action_store import ActionStore
from backend.errors import ActionNotReady, ActionNotWaiting, ActionUnclear, InvalidAction
from backend.models.action import ACTION_KINDS, Action, ActionKind
from backend.services.activepieces import Activepieces, Outcome
from backend.services.computer import Computer
from backend.services.computer_requests import NEEDS_BUTTON

logger = logging.getLogger(__name__)

MOST_RECIPIENTS = 10
MOST_TEXT_CHARS = 20_000  # Enough for the summary of a long document.
MOST_LINE_CHARS = 200
_ONE_ADDRESS = re.compile(r"[\w.+%-]+@[\w-]+(?:\.[\w-]+)+")


class ActionService:
    def __init__(
        self,
        settings: Settings,
        store: ActionStore,
        activepieces: Activepieces,
        computer: Computer,
        now: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._settings = settings
        self._store = store
        self._activepieces = activepieces
        self._computer = computer
        self._now = now

    @property
    def ready(self) -> dict[ActionKind, bool]:
        """Which actions are set up."""
        ready = {kind: kind in self._settings.webhooks for kind in ACTION_KINDS}
        return ready | {"computer": self._computer.ready}

    def recent(self) -> list[Action]:
        return self._store.recent()

    async def approve(self, action_id: int, fields: dict[str, str], again: bool = False) -> Action:
        """Send exactly these fields. They are what you saw when you pressed the button."""
        action = self._store.get(action_id)
        if not self.ready[action.kind]:
            title = (
                "Control your computer" if action.kind == "computer" else "Let JARVIS act for you"
            )
            raise ActionNotReady("This action is not set up.", f'See "{title}" in the README.')
        fields, message = _CHECKS[action.kind](fields, self._now())
        if action.status == "unknown" and not again:
            raise ActionUnclear(
                "It is not clear whether this was already sent.", "Look there before you repeat it."
            )
        if not self._store.start(action_id, fields, again):
            raise ActionNotWaiting("This was already sent or discarded.")

        started = time.perf_counter()
        try:
            outcome = await self._carry_out(action, message)
        except BaseException:  # Also when JARVIS is being closed.
            self._store.finish(action_id, "unknown", "JARVIS was interrupted while sending it.")
            raise
        self._store.finish(action_id, outcome.status, outcome.problem)
        # What was sent is private: never log it.
        logger.info(
            "Action %d (%s): %s after %.1fs",
            action_id, action.kind, outcome.status, time.perf_counter() - started,
        )  # fmt: skip
        return Action(
            action_id,
            action.kind,
            outcome.status,
            fields,
            self._now().astimezone(),
            outcome.problem,
        )

    async def _carry_out(self, action: Action, message: dict[str, Any]) -> Outcome:
        if action.kind == "computer":
            await self._computer.power(message["command"])
            return Outcome("done")
        return await self._activepieces.run(
            self._settings.webhooks[action.kind], {"id": action.id, "kind": action.kind, **message}
        )

    def edit(self, action_id: int, fields: dict[str, str]) -> Action:
        """Keep your changes to a draft, so that "Make it shorter" starts from them."""
        if not self._store.edit(action_id, fields):
            raise ActionNotWaiting("This was already sent or discarded.")
        return self._store.get(action_id)

    def discard(self, action_id: int) -> Action:
        self._store.get(action_id)
        if not self._store.discard(action_id):
            raise ActionNotWaiting("This was already sent or discarded.")
        return self._store.get(action_id)


Checked = tuple[dict[str, str], dict[str, Any]]


def _check_email(fields: dict[str, str], _: datetime) -> Checked:
    addresses = [part for part in re.split(r"[,;\s]+", fields.get("to", "")) if part]
    if not addresses:
        raise InvalidAction("Add the email address.")
    if wrong := next((a for a in addresses if not _ONE_ADDRESS.fullmatch(a)), None):
        raise InvalidAction(f'"{wrong}" is not an email address.')
    if len(addresses) > MOST_RECIPIENTS:
        raise InvalidAction(f"That is more than {MOST_RECIPIENTS} addresses.")
    checked = {
        "to": ", ".join(dict.fromkeys(addresses)),
        "subject": _line(fields, "subject", "Add a subject."),
        "text": _text(fields, "text", "The email has no text yet."),
    }
    return checked, dict(checked)


def _check_event(fields: dict[str, str], now: datetime) -> Checked:
    title = _line(fields, "title", "Add a title.")
    day = _day(fields)
    try:
        start = datetime.combine(day, datetime.strptime(fields.get("time", ""), "%H:%M").time())
    except ValueError:
        raise InvalidAction("Choose a start time.") from None
    minutes = fields.get("minutes", "").strip()
    if not minutes.isdecimal() or not 1 <= int(minutes) <= 24 * 60:
        raise InvalidAction("The length must be between 1 and 1440 minutes.")
    if start <= now:
        raise InvalidAction("That time is in the past.")
    # With the offset of this computer, 15:00 stays 15:00 wherever Activepieces runs.
    begin = start.astimezone()
    end = (start + timedelta(minutes=int(minutes))).astimezone()
    checked = {
        "title": title,
        "date": day.isoformat(),
        "time": f"{start:%H:%M}",
        "minutes": str(int(minutes)),
    }
    return checked, {"title": title, "start": begin.isoformat(), "end": end.isoformat()}


def _check_row(fields: dict[str, str], _: datetime) -> Checked:
    day = _day(fields)
    text = _line(fields, "text", "Say what the row is about.")
    amount = fields.get("amount", "").replace(",", "").strip()
    if amount and not re.fullmatch(r"-?\d{1,12}(?:\.\d{1,4})?", amount):
        raise InvalidAction("The amount must be a number, such as 250 or 45.50.")
    checked = {"date": day.isoformat(), "text": text, "amount": amount}
    # A sheet would calculate a text that starts with one of these, instead of showing it.
    safe_text = f"'{text}" if text[0] in "=+-@" else text
    number = float(amount) if "." in amount else int(amount) if amount else ""
    return checked, {"date": day.isoformat(), "text": safe_text, "amount": number}


def _check_computer(fields: dict[str, str], _: datetime) -> Checked:
    command = fields.get("command", "")
    if command not in NEEDS_BUTTON:
        raise InvalidAction("JARVIS cannot do that.")
    return {"command": command}, {"command": command}


_CHECKS: dict[ActionKind, Callable[[dict[str, str], datetime], Checked]] = {
    "email": _check_email,
    "event": _check_event,
    "row": _check_row,
    "computer": _check_computer,
}


def _line(fields: dict[str, str], name: str, missing: str) -> str:
    value = " ".join(fields.get(name, "").split())
    if not value:
        raise InvalidAction(missing)
    if len(value) > MOST_LINE_CHARS:
        raise InvalidAction(f"The {name} is too long: at most {MOST_LINE_CHARS} characters.")
    return value


def _text(fields: dict[str, str], name: str, missing: str) -> str:
    value = fields.get(name, "").replace("\r\n", "\n").strip()
    if not value:
        raise InvalidAction(missing)
    if len(value) > MOST_TEXT_CHARS:
        raise InvalidAction(f"The text is too long: at most {MOST_TEXT_CHARS:,} characters.")
    return value


def _day(fields: dict[str, str]) -> date:
    try:
        return date.fromisoformat(fields.get("date", ""))
    except ValueError:
        raise InvalidAction("Choose a date.") from None
