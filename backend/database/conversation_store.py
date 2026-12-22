"""Saves conversations and finds them again."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from backend.database.database import Database
from backend.errors import ConversationNotFound
from backend.models.conversation import Conversation, ConversationSummary, Message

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
            "SELECT role, content, created_at, stopped FROM messages "
            "WHERE conversation_id = ? ORDER BY id",
            (conversation_id,),
        )
        return Conversation(
            id=conversation_id,
            created_at=datetime.fromisoformat(created_at),
            updated_at=datetime.fromisoformat(updated_at),
            messages=[
                Message(role, content, datetime.fromisoformat(sent_at), bool(stopped))
                for role, content, sent_at, stopped in rows
            ],
            context_start=context_start,
            notes=notes,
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
        self, conversation: Conversation, question: str, answer: str, stopped: bool = False
    ) -> None:
        """Save a question together with its answer, so a question is never left alone."""
        new = [Message("user", question), Message("assistant", answer, stopped=stopped)]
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
                return  # Deleted while JARVIS was answering. Do not bring it back.
            connection.executemany(
                "INSERT INTO messages (conversation_id, role, content, created_at, stopped) "
                "VALUES (?, ?, ?, ?, ?)",
                [
                    (conversation.id, m.role, m.content, _to_text(m.created_at), int(m.stopped))
                    for m in new
                ],
            )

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
