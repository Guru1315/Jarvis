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
    """
    CREATE TABLE documents (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        name           TEXT NOT NULL,
        pages          INTEGER NOT NULL,
        fingerprint    TEXT NOT NULL UNIQUE,
        added_at       TEXT NOT NULL,
        search_model   TEXT NOT NULL,
        notes          TEXT NOT NULL DEFAULT '',
        notes_until    INTEGER NOT NULL DEFAULT 0,
        notes_complete INTEGER NOT NULL DEFAULT 0
    ) STRICT;

    CREATE TABLE passages (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        document_id INTEGER NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
        page        INTEGER NOT NULL,
        text        TEXT NOT NULL,
        vector      BLOB
    ) STRICT;
    CREATE INDEX passages_by_document ON passages (document_id, id);
    CREATE INDEX passages_without_vector ON passages (id) WHERE vector IS NULL;

    -- An index of every word, like the one at the back of a book. 'porter' makes "days" also
    -- find "day". The categories keep the vowel signs of Tamil and Hindi inside their words.
    CREATE VIRTUAL TABLE passage_words USING fts5(
        text, content = 'passages', content_rowid = 'id',
        tokenize = "porter unicode61 remove_diacritics 2 categories 'L* N* Co Mn Mc'"
    );
    CREATE TRIGGER passage_added AFTER INSERT ON passages BEGIN
        INSERT INTO passage_words (rowid, text) VALUES (new.id, new.text);
    END;
    CREATE TRIGGER passage_deleted AFTER DELETE ON passages BEGIN
        INSERT INTO passage_words (passage_words, rowid, text)
        VALUES ('delete', old.id, old.text);
    END;

    -- The documents that a conversation is about.
    CREATE TABLE conversation_documents (
        conversation_id TEXT NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
        document_id     INTEGER NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
        PRIMARY KEY (conversation_id, document_id)
    ) STRICT, WITHOUT ROWID;
    CREATE INDEX conversations_by_document ON conversation_documents (document_id);

    -- The passages that say the same as a reply, so that you can check it.
    CREATE TABLE sources (
        message_id INTEGER NOT NULL REFERENCES messages (id) ON DELETE CASCADE,
        passage_id INTEGER NOT NULL REFERENCES passages (id) ON DELETE CASCADE,
        PRIMARY KEY (message_id, passage_id)
    ) STRICT, WITHOUT ROWID;
    CREATE INDEX sources_by_passage ON sources (passage_id);
    """,
    """
    -- What JARVIS prepared for you to approve, and what became of it.
    CREATE TABLE actions (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        message_id INTEGER NOT NULL REFERENCES messages (id) ON DELETE CASCADE,
        kind       TEXT NOT NULL,
        status     TEXT NOT NULL DEFAULT 'waiting' CHECK (
            status IN ('waiting', 'sending', 'done', 'failed', 'unknown', 'discarded')
        ),
        fields     TEXT NOT NULL,
        changed_at TEXT NOT NULL,
        problem    TEXT NOT NULL DEFAULT ''
    ) STRICT;
    CREATE INDEX actions_by_message ON actions (message_id);
    """,
    """
    -- Both hold only hashes, which cannot be turned back into the password or the keys.
    CREATE TABLE password (
        id   INTEGER PRIMARY KEY CHECK (id = 1),
        hash TEXT NOT NULL
    ) STRICT;

    CREATE TABLE devices (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        key_hash     TEXT NOT NULL UNIQUE,
        name         TEXT NOT NULL,
        signed_in_at TEXT NOT NULL,
        last_used_at TEXT NOT NULL
    ) STRICT;
    """,
)


class Database:
    def __init__(self, path: Path) -> None:
        self._path = path
        try:
            # 0o700: only your own account may open the folder. This also works on Windows, where
            # every account of the computer could read it otherwise, for example on a second drive.
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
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
