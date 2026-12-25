"""Saves what JARVIS proposed, and what became of it."""

import json
from datetime import UTC, datetime

from backend.database.database import Database
from backend.errors import ActionNotFound
from backend.models.action import Action, ActionStatus

COLUMNS = "actions.id, kind, status, fields, changed_at, problem"


def to_action(row: tuple) -> Action:
    id, kind, status, fields, changed_at, problem = row
    return Action(id, kind, status, json.loads(fields), datetime.fromisoformat(changed_at), problem)


class ActionStore:
    def __init__(self, database: Database) -> None:
        self._database = database
        self._settle_interrupted()

    def get(self, action_id: int) -> Action:
        rows = self._database.read(f"SELECT {COLUMNS} FROM actions WHERE id = ?", (action_id,))
        if not rows:
            raise ActionNotFound(
                "That draft does not exist.", "Its conversation may have been deleted."
            )
        return to_action(rows[0])

    def recent(self, limit: int = 50) -> list[Action]:
        """Everything you approved, the latest first."""
        rows = self._database.read(
            f"SELECT {COLUMNS} FROM actions WHERE status NOT IN ('waiting', 'discarded') "
            "ORDER BY changed_at DESC, id DESC LIMIT ?",
            (limit,),
        )
        return [to_action(row) for row in rows]

    def edit(self, action_id: int, fields: dict[str, str]) -> bool:
        action = self.get(action_id)
        known = {name: value for name, value in fields.items() if name in action.fields}
        open_ones = ("waiting", "failed", "unknown")
        if action.status not in open_ones:
            return False
        return self._change(
            action_id,
            action.status,
            open_ones,
            fields=action.fields | known,
            problem=action.problem,
        )

    def start(self, action_id: int, fields: dict[str, str], again: bool) -> bool:
        """Claim an action before it is sent. False if someone else was faster.

        The check and the change are one step, so two clicks can never send the same email twice.
        """
        allowed = ("waiting", "failed", "unknown") if again else ("waiting", "failed")
        return self._change(action_id, "sending", allowed, fields=fields)

    def finish(self, action_id: int, status: ActionStatus, problem: str = "") -> bool:
        return self._change(action_id, status, ("sending",), problem=problem)

    def discard(self, action_id: int) -> bool:
        return self._change(action_id, "discarded", ("waiting", "failed"))

    def _change(
        self,
        action_id: int,
        status: ActionStatus,
        allowed: tuple[ActionStatus, ...],
        fields: dict[str, str] | None = None,
        problem: str = "",
    ) -> bool:
        with self._database.transaction() as connection:
            changed = connection.execute(
                "UPDATE actions SET status = ?, changed_at = ?, problem = ?, "
                "fields = coalesce(?, fields) "
                f"WHERE id = ? AND status IN ({', '.join('?' * len(allowed))})",
                (
                    status,
                    datetime.now(UTC).isoformat(timespec="microseconds"),
                    problem,
                    json.dumps(fields, ensure_ascii=False) if fields is not None else None,
                    action_id,
                    *allowed,
                ),
            )
        return changed.rowcount == 1

    def _settle_interrupted(self) -> None:
        """JARVIS was closed while something was on its way. Nobody knows whether it arrived."""
        with self._database.transaction() as connection:
            connection.execute(
                "UPDATE actions SET status = 'unknown', problem = ? WHERE status = 'sending'",
                ("JARVIS was closed before Activepieces answered.",),
            )
