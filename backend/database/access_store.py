"""Saves the password and the devices that are signed in, both only as hashes."""

from dataclasses import dataclass
from datetime import datetime

from backend.database.database import Database


@dataclass(frozen=True)
class Device:
    id: int
    name: str
    signed_in_at: datetime
    last_used_at: datetime


class AccessStore:
    def __init__(self, database: Database) -> None:
        self._database = database

    def password_hash(self) -> str | None:
        rows = self._database.read("SELECT hash FROM password")
        return rows[0][0] if rows else None

    def save_password(self, password_hash: str) -> None:
        """A new password also signs out every device."""
        with self._database.transaction() as connection:
            connection.execute(
                "INSERT INTO password (id, hash) VALUES (1, ?) "
                "ON CONFLICT (id) DO UPDATE SET hash = excluded.hash",
                (password_hash,),
            )
            connection.execute("DELETE FROM devices")

    def remove_password(self) -> None:
        with self._database.transaction() as connection:
            connection.execute("DELETE FROM password")
            connection.execute("DELETE FROM devices")

    def add_device(self, key_hash: str, name: str, now: datetime) -> None:
        with self._database.transaction() as connection:
            connection.execute(
                "INSERT INTO devices (key_hash, name, signed_in_at, last_used_at) "
                "VALUES (?, ?, ?, ?)",
                (key_hash, name, now.isoformat(), now.isoformat()),
            )

    def find_device(self, key_hash: str) -> Device | None:
        rows = self._database.read(f"{_DEVICES} WHERE key_hash = ?", (key_hash,))
        return _device(rows[0]) if rows else None

    def devices(self) -> list[Device]:
        """The one that was used last comes first."""
        rows = self._database.read(f"{_DEVICES} ORDER BY last_used_at DESC, id DESC")
        return [_device(row) for row in rows]

    def mark_used(self, device_id: int, now: datetime) -> None:
        with self._database.transaction() as connection:
            connection.execute(
                "UPDATE devices SET last_used_at = ? WHERE id = ?", (now.isoformat(), device_id)
            )

    def remove_device(self, device_id: int) -> bool:
        with self._database.transaction() as connection:
            return connection.execute("DELETE FROM devices WHERE id = ?", (device_id,)).rowcount > 0

    def remove_unused(self, since: datetime) -> None:
        with self._database.transaction() as connection:
            connection.execute("DELETE FROM devices WHERE last_used_at < ?", (since.isoformat(),))


_DEVICES = "SELECT id, name, signed_in_at, last_used_at FROM devices"


def _device(row: tuple) -> Device:
    device_id, name, signed_in_at, last_used_at = row
    return Device(
        device_id,
        name,
        datetime.fromisoformat(signed_in_at),
        datetime.fromisoformat(last_used_at),
    )
