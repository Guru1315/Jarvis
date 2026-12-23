"""What JARVIS keeps of a PDF: its text in small passages, not the file itself."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Passage:
    """A few sentences from one page."""

    id: int
    document_id: int
    document: str
    page: int
    text: str


@dataclass(frozen=True)
class Document:
    id: int
    name: str
    pages: int
    added_at: datetime
    passages: int
    # Passages that can be found by their meaning, and not only by their words.
    searchable: int
    # JARVIS's own notes on the whole document, for summaries, and how far it has read.
    notes: str = ""
    notes_until: int = 0
    notes_complete: bool = False


@dataclass(frozen=True)
class Prompt:
    """A question the way the model sees it, together with what it needs to answer."""

    text: str
    passages: tuple[Passage, ...] = ()
    # Goes above the answer when a reply is about several documents, one after the other.
    heading: str = ""
