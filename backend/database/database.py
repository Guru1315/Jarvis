"""The SQLite file that holds everything JARVIS remembers.

SQLite is a complete database inside a single file. It comes with Python and needs no
separate program. A saved change survives a crash or a power cut, and a change that was
interrupted half-way is undone the next time the file is opened.
"""

import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from backend.errors import StorageFailed

# One script for each version of the database. To change the tables, add a script to the
# end and never edit an older one: existing files only run the scripts they have not seen.
MIGRATIONS = (
    """
    CREATE TABLE conversations (
        id            TEXT PRIMARY KEY,
        title         TEXT NOT NULL DEFAULT '',
        created_at    TEXT NOT NULL,
        updated_at    TEXT NOT NULL,
        context_start INTEGER NOT NULL DEFAULT 0,
        notes         TEXT NOT NULL DEFAULT ''
    ) STRICT;
    CREATE INDEX conversations_by_last_use ON conversations (updated_at);

    CREATE TABLE messages (
        id              INTEGER PRIMARY KEY,
        conversation_id TEXT NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
        role            TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
        content         TEXT NOT NULL,
        created_at      TEXT NOT NULL,
        stopped         INTEGER NOT NULL DEFAULT 0
    ) STRICT;
    CREATE INDEX messages_by_conversation ON messages (conversation_id, id);

    CREATE TABLE memories (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        text       TEXT NOT NULL UNIQUE COLLATE NOCASE,
        created_at TEXT NOT NULL
    ) STRICT;

    CREATE TABLE preferences (
        key   TEXT PRIMARY KEY,
        value TEXT NOT NULL
    ) STRICT;
    """,
)


class Database:
    def __init__(self, path: Path) -> None:
        self._path = path
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            # Everything runs on the server's single event loop, so only one call is ever
            # active, and a save takes milliseconds. autocommit=True leaves transactions to
            # transaction() below instead of letting Python start them by itself.
            self._connection = sqlite3.connect(path, autocommit=True, check_same_thread=False)
        except (OSError, sqlite3.Error) as error:
            raise self._failed(error) from error
        try:
            # SQLite ignores links between tables unless asked, for historical reasons.
            self._connection.execute("PRAGMA foreign_keys = ON")
            # Overwrite deleted text with zeros, so "delete" really removes it from the file.
            self._connection.execute("PRAGMA secure_delete = ON")
            self._migrate()
        except sqlite3.Error as error:
            self.close()
            raise self._failed(error) from error
        except StorageFailed:
            self.close()
            raise

    def close(self) -> None:
        self._connection.close()

    def read(self, sql: str, values: Sequence[object] = ()) -> list[tuple]:
        try:
            return self._connection.execute(sql, values).fetchall()
        except sqlite3.Error as error:
            raise self._failed(error) from error

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Everything inside is saved together or, if anything goes wrong, not at all."""
        try:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                yield self._connection
                self._connection.execute("COMMIT")
            finally:
                if self._connection.in_transaction:
                    self._connection.execute("ROLLBACK")
        except sqlite3.Error as error:
            raise self._failed(error) from error

    def _migrate(self) -> None:
        version = self._connection.execute("PRAGMA user_version").fetchone()[0]
        if version > len(MIGRATIONS):
            raise StorageFailed(
                f"{self._path} was made by a newer version of JARVIS.",
                "Update JARVIS, or set JARVIS_DATABASE to another file.",
            )
        for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
            with self.transaction() as connection:
                connection.executescript(f"{script}; PRAGMA user_version = {number};")

    def _failed(self, error: Exception) -> StorageFailed:
        return StorageFailed(
            f"JARVIS cannot use its database {self._path}: {error}.",
            "Check the path, that the disk is not full and that no other program uses the file.",
        )
