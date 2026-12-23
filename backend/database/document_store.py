"""Saves the text of your documents and finds passages in it."""

from collections.abc import Iterable, Sequence
from datetime import UTC, datetime

from backend.database.database import Database
from backend.errors import DocumentNotFound
from backend.models.document import Document, Passage

_DOCUMENT = (
    "SELECT id, name, pages, added_at, "
    "(SELECT count(*) FROM passages WHERE document_id = documents.id), "
    "(SELECT count(vector) FROM passages WHERE document_id = documents.id), "
    "notes, notes_until, notes_complete FROM documents "
)
_PASSAGE = (
    "SELECT passages.id, document_id, name, page, text "
    "FROM passages JOIN documents ON documents.id = document_id "
)


class DocumentStore:
    def __init__(self, database: Database, search_model: str) -> None:
        self._database = database
        self._search_model = search_model
        self._forget_vectors_of_other_models()

    def add(
        self, name: str, pages: int, fingerprint: str, passages: Iterable[tuple[int, str]]
    ) -> Document:
        """Save a document. Each passage is its page number and its text."""
        with self._database.transaction() as connection:
            document_id = connection.execute(
                "INSERT INTO documents (name, pages, fingerprint, added_at, search_model) "
                "VALUES (?, ?, ?, ?, ?)",
                (name, pages, fingerprint, datetime.now(UTC).isoformat(), self._search_model),
            ).lastrowid
            connection.executemany(
                "INSERT INTO passages (document_id, page, text) VALUES (?, ?, ?)",
                ((document_id, page, text) for page, text in passages),
            )
        return self.get(document_id)

    def get(self, document_id: int) -> Document:
        found = self._documents("WHERE id = ?", document_id)
        if not found:
            raise DocumentNotFound(
                "That document is no longer there.", "Open Documents to see what you have added."
            )
        return found[0]

    def all(self) -> list[Document]:
        """The newest first."""
        return self._documents("ORDER BY id DESC")

    def with_fingerprint(self, fingerprint: str) -> Document | None:
        return next(iter(self._documents("WHERE fingerprint = ?", fingerprint)), None)

    def delete(self, document_id: int) -> None:
        with self._database.transaction() as connection:
            deleted = connection.execute("DELETE FROM documents WHERE id = ?", (document_id,))
            # The word index only marks words as deleted, and they stay in the file. Only writing
            # it anew removed them all: "secure-delete" and "optimize" both left some behind.
            connection.execute("INSERT INTO passage_words (passage_words) VALUES ('rebuild')")
        if deleted.rowcount == 0:
            raise DocumentNotFound("That document is no longer there.")

    def save_notes(self, document_id: int, notes: str, until: int, complete: bool) -> None:
        """Save notes on a document that has been read up to and including one passage."""
        with self._database.transaction() as connection:
            connection.execute(
                "UPDATE documents SET notes = ?, notes_until = ?, notes_complete = ? WHERE id = ?",
                (notes, until, int(complete), document_id),
            )

    # --- Passages --------------------------------------------------------------------

    def passages(self, document_ids: Sequence[int], after: int = 0) -> list[Passage]:
        """All passages in reading order, or only those after a certain one."""
        rows = self._database.read(
            f"{_PASSAGE} WHERE document_id IN ({_marks(document_ids)}) AND passages.id > ? "
            "ORDER BY document_id, passages.id",
            (*document_ids, after),
        )
        return [Passage(*row) for row in rows]

    def vectors(self, document_ids: Sequence[int]) -> list[tuple[int, bytes]]:
        return self._database.read(
            "SELECT id, vector FROM passages "
            f"WHERE document_id IN ({_marks(document_ids)}) AND vector IS NOT NULL",
            document_ids,
        )

    def with_words(self, words: Sequence[str], document_ids: Sequence[int]) -> list[int]:
        """The passages that contain at least one of the words, the best match first."""
        if not words:
            return []
        # In quotes, so that no word is mistaken for a search command such as NOT.
        query = " OR ".join('"{}"'.format(word.replace('"', '""')) for word in words)
        rows = self._database.read(
            "SELECT passages.id FROM passage_words JOIN passages ON passages.id = passage_words.rowid "
            f"WHERE passage_words MATCH ? AND document_id IN ({_marks(document_ids)}) "
            "ORDER BY bm25(passage_words)",
            (query, *document_ids),
        )
        return [id for (id,) in rows]

    def without_vector(self, limit: int) -> list[tuple[int, str]]:
        return self._database.read(
            "SELECT id, text FROM passages WHERE vector IS NULL ORDER BY id LIMIT ?", (limit,)
        )

    def save_vectors(self, vectors: Iterable[tuple[int, bytes]]) -> None:
        with self._database.transaction() as connection:
            connection.executemany(
                "UPDATE passages SET vector = ? WHERE id = ?",
                ((vector, passage_id) for passage_id, vector in vectors),
            )

    def _documents(self, condition: str, *values: object) -> list[Document]:
        return [
            Document(
                id, name, pages, datetime.fromisoformat(added_at), passages, searchable,
                notes, notes_until, bool(complete),
            )  # fmt: skip
            for id, name, pages, added_at, passages, searchable, notes, notes_until, complete
            in self._database.read(_DOCUMENT + condition, values)
        ]  # fmt: skip

    def _forget_vectors_of_other_models(self) -> None:
        """Two models describe the same meaning with different numbers, so they never mix."""
        with self._database.transaction() as connection:
            connection.execute(
                "UPDATE passages SET vector = NULL WHERE document_id IN "
                "(SELECT id FROM documents WHERE search_model <> ?)",
                (self._search_model,),
            )
            connection.execute("UPDATE documents SET search_model = ?", (self._search_model,))


def _marks(values: Sequence[object]) -> str:
    """One question mark for each value, for "IN (?, ?, ?)"."""
    return ", ".join("?" * len(values))
