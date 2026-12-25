"""Saves conversations and finds them again."""

import json
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from backend.database.action_store import COLUMNS, to_action
from backend.database.database import Database
from backend.errors import ConversationNotFound
from backend.models.action import Action, Draft
from backend.models.conversation import Conversation, ConversationSummary, Message
from backend.models.document import Passage

MAX_SEARCH_WORDS = 8


class ConversationStore:
    def __init__(self, database: Database) -> None:
        self._database = database
        self._remove_unused()

    def create(self) -> Conversation:
        conversation = Conversation(id=uuid4().hex)
        created = _to_text(conversation.created_at)
        with self._database.transaction() as connection:
            connection.execute(
                "INSERT INTO conversations (id, created_at, updated_at) VALUES (?, ?, ?)",
                (conversation.id, created, created),
            )
        return conversation

    def get(self, conversation_id: str) -> Conversation:
        found = self._database.read(
            "SELECT created_at, updated_at, context_start, notes FROM conversations WHERE id = ?",
            (conversation_id,),
        )
        if not found:
            raise ConversationNotFound(
                "That conversation does not exist.",
                "It may have been deleted. Leave out conversation_id to start a new one.",
            )
        created_at, updated_at, context_start, notes = found[0]
        rows = self._database.read(
            "SELECT id, role, content, created_at, stopped FROM messages "
            "WHERE conversation_id = ? ORDER BY id",
            (conversation_id,),
        )
        sources = self._sources(conversation_id)
        actions = self._actions(conversation_id)
        documents = self._database.read(
            "SELECT document_id FROM conversation_documents WHERE conversation_id = ?",
            (conversation_id,),
        )
        return Conversation(
            id=conversation_id,
            created_at=datetime.fromisoformat(created_at),
            updated_at=datetime.fromisoformat(updated_at),
            messages=[
                Message(
                    role,
                    content,
                    datetime.fromisoformat(sent_at),
                    bool(stopped),
                    tuple(sources.get(id, ())),
                    tuple(actions.get(id, ())),
                )  # fmt: skip
                for id, role, content, sent_at, stopped in rows
            ],
            context_start=context_start,
            notes=notes,
            document_ids=[document_id for (document_id,) in documents],
        )

    def list_recent(self, search: str = "", limit: int = 200) -> list[ConversationSummary]:
        """The most recently used first. With a search, only those that contain every word."""
        conditions = ["EXISTS (SELECT 1 FROM messages WHERE conversation_id = conversations.id)"]
        values: list[object] = []
        for word in search.split()[:MAX_SEARCH_WORDS]:
            conditions.append(
                "EXISTS (SELECT 1 FROM messages WHERE conversation_id = conversations.id "
                r"AND content LIKE ? ESCAPE '\')"
            )
            values.append(f"%{_escape_like(word)}%")
        rows = self._database.read(
            f"SELECT id, title, updated_at FROM conversations WHERE {' AND '.join(conditions)} "
            "ORDER BY updated_at DESC, rowid DESC LIMIT ?",
            (*values, limit),
        )
        return [
            ConversationSummary(id, title, datetime.fromisoformat(updated_at))
            for id, title, updated_at in rows
        ]

    def add_turn(
        self,
        conversation: Conversation,
        question: str,
        answer: str,
        stopped: bool = False,
        sources: tuple[Passage, ...] = (),
        drafts: Sequence[Draft] = (),
        replaces: Action | None = None,
    ) -> tuple[Action, ...]:
        """Save a question together with its answer, so a question is never left alone.

        Returns what is now waiting for approval. A changed draft replaces the one before it.
        """
        reply = Message("assistant", answer, stopped=stopped, sources=sources)
        new = [Message("user", question), reply]
        conversation.messages += new
        conversation.updated_at = new[-1].created_at
        with self._database.transaction() as connection:
            changed = connection.execute(
                "UPDATE conversations SET title = ?, updated_at = ?, context_start = ? "
                "WHERE id = ?",
                (
                    conversation.title,
                    _to_text(conversation.updated_at),
                    conversation.context_start,
                    conversation.id,
                ),
            )
            if changed.rowcount == 0:
                return ()  # Deleted while JARVIS was answering. Do not bring it back.
            for message in new:
                reply_id = connection.execute(
                    "INSERT INTO messages (conversation_id, role, content, created_at, stopped) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (
                        conversation.id,
                        message.role,
                        message.content,
                        _to_text(message.created_at),
                        int(message.stopped),
                    ),
                ).lastrowid
            # A document can be deleted while JARVIS answers. Then there is nothing to point to.
            connection.executemany(
                "INSERT INTO sources (message_id, passage_id) "
                "SELECT ?, id FROM passages WHERE id = ?",
                [(reply_id, passage.id) for passage in sources],
            )
            connection.execute(
                "DELETE FROM conversation_documents WHERE conversation_id = ?", (conversation.id,)
            )
            connection.executemany(
                "INSERT INTO conversation_documents (conversation_id, document_id) "
                "SELECT ?, id FROM documents WHERE id = ?",
                [(conversation.id, document_id) for document_id in conversation.document_ids],
            )
            if replaces:
                connection.execute(
                    "UPDATE actions SET status = 'discarded' WHERE id = ? AND status = 'waiting'",
                    (replaces.id,),
                )
            changed_at = _to_text(conversation.updated_at)
            for draft in drafts:
                connection.execute(
                    "INSERT INTO actions (message_id, kind, fields, changed_at) "
                    "VALUES (?, ?, ?, ?)",
                    (
                        reply_id,
                        draft.kind,
                        json.dumps(draft.fields, ensure_ascii=False),
                        changed_at,
                    ),
                )
        actions = tuple(self._actions(conversation.id).get(reply_id, ())) if drafts else ()
        conversation.messages[-1] = replace(reply, actions=actions)
        return actions

    def save_notes(self, conversation_id: str, notes: str, context_start: int) -> None:
        """Replace the messages before context_start by notes, in what the model sees."""
        with self._database.transaction() as connection:
            connection.execute(
                "UPDATE conversations SET notes = ?, context_start = ? WHERE id = ?",
                (notes, context_start, conversation_id),
            )

    def delete(self, conversation_id: str) -> None:
        with self._database.transaction() as connection:
            deleted = connection.execute(
                "DELETE FROM conversations WHERE id = ?", (conversation_id,)
            )
        if deleted.rowcount == 0:
            raise ConversationNotFound("That conversation does not exist.")

    def _sources(self, conversation_id: str) -> dict[int, list[Passage]]:
        """The passages behind each reply, by the number of the message."""
        rows = self._database.read(
            "SELECT message_id, passages.id, document_id, name, page, text FROM sources "
            "JOIN messages ON messages.id = message_id JOIN passages ON passages.id = passage_id "
            "JOIN documents ON documents.id = document_id "
            "WHERE conversation_id = ? ORDER BY document_id, passages.id",
            (conversation_id,),
        )
        sources: dict[int, list[Passage]] = {}
        for message_id, *passage in rows:
            sources.setdefault(message_id, []).append(Passage(*passage))
        return sources

    def _actions(self, conversation_id: str) -> dict[int, list[Action]]:
        """What was prepared with each reply, by the number of the message."""
        rows = self._database.read(
            f"SELECT message_id, {COLUMNS} FROM actions "
            "JOIN messages ON messages.id = message_id "
            "WHERE conversation_id = ? ORDER BY actions.id",
            (conversation_id,),
        )
        actions: dict[int, list[Action]] = {}
        for message_id, *action in rows:
            actions.setdefault(message_id, []).append(to_action(tuple(action)))
        return actions

    def _remove_unused(self) -> None:
        """Clear out conversations whose first message was never answered."""
        yesterday = _to_text(datetime.now(UTC) - timedelta(days=1))
        with self._database.transaction() as connection:
            connection.execute(
                "DELETE FROM conversations WHERE created_at < ? AND NOT EXISTS "
                "(SELECT 1 FROM messages WHERE conversation_id = conversations.id)",
                (yesterday,),
            )


def _to_text(moment: datetime) -> str:
    # Always the same length, so sorting the text also sorts the times.
    return moment.astimezone(UTC).isoformat(timespec="microseconds")


def _escape_like(word: str) -> str:
    r"""In a LIKE pattern, % and _ mean "anything". Search for the characters themselves."""
    return word.replace("\\", r"\\").replace("%", r"\%").replace("_", r"\_")
