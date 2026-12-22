"""Saves what JARVIS knows about you: facts and preferences."""

from datetime import UTC, datetime

from backend.database.database import Database
from backend.errors import MemoryNotFound
from backend.models.memory import Memory, Preferences


class MemoryStore:
    def __init__(self, database: Database) -> None:
        self._database = database

    def facts(self) -> list[Memory]:
        """The oldest first."""
        rows = self._database.read("SELECT id, text, created_at FROM memories ORDER BY id")
        return [
            Memory(id=id, text=text, created_at=datetime.fromisoformat(created_at))
            for id, text, created_at in rows
        ]

    def add(self, text: str) -> Memory:
        created_at = datetime.now(UTC)
        with self._database.transaction() as connection:
            added = connection.execute(
                "INSERT INTO memories (text, created_at) VALUES (?, ?)",
                (text, created_at.isoformat()),
            )
        return Memory(id=added.lastrowid, text=text, created_at=created_at)

    def delete(self, memory_id: int) -> None:
        with self._database.transaction() as connection:
            deleted = connection.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
        if deleted.rowcount == 0:
            raise MemoryNotFound("That is not in JARVIS's memory.")

    def preferences(self) -> Preferences:
        return Preferences.model_validate(
            dict(self._database.read("SELECT key, value FROM preferences"))
        )

    def save_preferences(self, preferences: Preferences) -> None:
        with self._database.transaction() as connection:
            connection.executemany(
                "INSERT INTO preferences (key, value) VALUES (?, ?) "
                "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                list(preferences.model_dump().items()),
            )
