"""Reads a whole document, so that JARVIS can summarise it.

The model can only read a page or two at once. For a longer document JARVIS reads one part after
the other and writes short notes on each. The summary is then written from the notes. The notes
are saved: you can stop at any time and go on later, and the next summary needs only the notes.
"""

import re
import time
from collections.abc import AsyncIterator, Iterator, Sequence
from contextlib import aclosing

from backend.config.prompts import part_request, with_document_notes, with_full_text
from backend.config.settings import Settings
from backend.database.document_store import DocumentStore
from backend.models.document import Document, Passage, Prompt
from backend.services.ollama_client import ThinkingSupport
from backend.services.tokens import estimate_tokens
from backend.services.writer import Writer

# Enough for about six short points.
NOTES_TOKENS = 200
# Each round makes the notes several times shorter, so even 500 pages need only a few.
MOST_ROUNDS = 6

_DOCUMENT_WORDS = r"(?:document|pdf|file|paper|book|report|text)s?"
_WANTS_ALL = re.compile(
    r"\b(?:summar\w+|overview|(?:main|key) (?:points?|ideas?)|gist|tl;?dr"
    rf"|what(?:'s|’s| is| are)\b.*\babout|(?:explain|describe)\b.*\b{_DOCUMENT_WORDS})\b"
)
# With any other word, the request is about a topic: "Summarise the rules for visitors".
_SAYS_NO_TOPIC = re.compile(
    rf"{_DOCUMENT_WORDS}|summar\w+|overview|gist|tl|dr|about|explain|describe|main|key|points?|"
    r"ideas?|bullets?|sentences?|words?|paragraphs?|lines?|lists?|short|brief|briefly|quick|"
    r"simple|simply|long|detailed|most|important|whole|entire|full|all|some|few|one|two|three|"
    r"four|five|six|seven|eight|nine|ten|a|an|the|this|that|these|those|it|its|them|of|in|on|for|"
    r"to|as|and|with|me|my|i|you|your|please|can|could|would|give|make|write|tell|show|need|want|"
    r"what|s|is|are|jarvis|hey|hi|now|again"
)


def asks_for_overview(message: str, names: Sequence[str]) -> bool:
    """Is this about the document as a whole? If not, JARVIS searches for the right passages.

    This is a fixed rule and not a decision by the model, so it is instant and predictable.
    """
    text = message.casefold()
    for name in sorted(names, key=len, reverse=True):
        for form in (name.casefold(), name.casefold().removesuffix(".pdf")):
            text = text.replace(form, " document ")
    words = re.findall(r"[^\W\d_]+", text)
    return bool(_WANTS_ALL.search(text)) and all(map(_SAYS_NO_TOPIC.fullmatch, words))


class Overview:
    def __init__(self, settings: Settings, store: DocumentStore, writer: Writer) -> None:
        self._settings = settings
        self._store = store
        self._writer = writer

    async def prompts(
        self, question: str, documents: Sequence[Document], support: ThinkingSupport
    ) -> AsyncIterator[str | Prompt]:
        """Yield what JARVIS is doing, and one prompt for each document when it is ready."""
        for document in documents:
            heading = document.name if len(documents) > 1 else ""
            passages = self._store.passages([document.id])
            if _size(passages) <= self._settings.overview_tokens:
                text = " ".join(passage.text for passage in passages)
                yield Prompt(with_full_text(question, document, text), heading=heading)
                continue
            if not document.notes_complete:
                async with aclosing(self._take_notes(document, support)) as steps:
                    async for step in steps:
                        yield step
            notes = self._store.get(document.id).notes
            yield Prompt(with_document_notes(question, document, notes), heading=heading)

    async def _take_notes(self, document: Document, support: ThinkingSupport) -> AsyncIterator[str]:
        """Read the rest of the document, part by part, and save the notes after each part."""
        parts = list(self._parts(self._store.passages([document.id], after=document.notes_until)))
        notes, until = document.notes, document.notes_until
        started = time.perf_counter()
        for number, part in enumerate(parts):
            self._store.get(document.id)  # Stop if you have deleted it in the meantime.
            step = f"Reading {document.name}, page {part[0].page} of {document.pages}"
            if number:
                seconds = (time.perf_counter() - started) / number * (len(parts) - number)
                step += f", {_duration(seconds)} left"
            yield step
            text = " ".join(passage.text for passage in part)
            notes = f"{notes}\n{await self._write(part_request(document.name, text), support)}".strip()
            until = part[-1].id
            self._store.save_notes(document.id, notes, until, complete=False)

        for _ in range(MOST_ROUNDS):
            if estimate_tokens(notes) <= self._settings.document_notes_tokens:
                break
            yield f"Putting the notes on {document.name} together"
            notes = await self._condense(document.name, notes, support)
        self._store.save_notes(document.id, notes, until, complete=True)

    async def _condense(self, name: str, notes: str, support: ThinkingSupport) -> str:
        """The notes on a long document are too long themselves. Make notes on the notes.

        Details get lost here, so it stops as soon as the rest fits.
        """
        groups = [""]
        for line in notes.splitlines():
            longer = f"{groups[-1]}\n{line}".strip()
            if groups[-1] and estimate_tokens(longer) > self._settings.overview_tokens // 2:
                groups.append(line)
            else:
                groups[-1] = longer
        for number, group in enumerate(groups):
            groups[number] = await self._write(part_request(name, group), support)
            if estimate_tokens("\n".join(groups)) <= self._settings.document_notes_tokens:
                break
        return "\n".join(groups)

    async def _write(self, request: str, support: ThinkingSupport) -> str:
        messages = [{"role": "user", "content": request}]
        limit = min(NOTES_TOKENS, self._settings.overview_tokens // 4)
        notes = ""
        cut_off = False
        async with aclosing(self._writer.write(messages, support, False, limit)) as chunks:
            async for chunk in chunks:
                notes += chunk.content
                cut_off = cut_off or chunk.done_reason == "length"
        if cut_off:
            notes = notes.rpartition("\n")[0] or notes  # The last line is not complete.
        return notes.strip()

    def _parts(self, passages: Sequence[Passage]) -> Iterator[list[Passage]]:
        part: list[Passage] = []
        for passage in passages:
            if part and _size([*part, passage]) > self._settings.overview_tokens:
                yield part
                part = []
            part.append(passage)
        if part:
            yield part


def _size(passages: Sequence[Passage]) -> int:
    return estimate_tokens(" ".join(passage.text for passage in passages))


def _duration(seconds: float) -> str:
    minutes = round(seconds / 60)
    if minutes == 0:
        return "less than a minute"
    return "about a minute" if minutes == 1 else f"about {minutes} minutes"
