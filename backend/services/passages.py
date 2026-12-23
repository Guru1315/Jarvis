"""Cuts a text into passages: small enough to search, large enough to make sense."""

import re
from collections.abc import Iterator, Sequence

# Measured with 41 questions about three documents: 45 words found as many answers as longer
# passages, and JARVIS reads less that has nothing to do with the question.
PASSAGE_WORDS = 45
# For scripts such as Tamil, where each letter takes three bytes and far more tokens.
PASSAGE_BYTES = 600
_LONGEST_WORD = 100

_SENTENCE_END = re.compile(r"(?<=[.!?।])\s+")


def cut_into_passages(pages: Sequence[str]) -> list[tuple[int, str]]:
    """Return the page number and the text of each passage.

    A passage is made of whole sentences and never continues on the next page.
    """
    passages = []
    for number, text in enumerate(pages, start=1):
        passage: list[str] = []
        for sentence in _SENTENCE_END.split(text):
            for part in _short_parts(sentence):
                if passage and _too_long([*passage, *part]):
                    passages.append((number, " ".join(passage)))
                    passage = []
                passage += part
        if passage:
            passages.append((number, " ".join(passage)))
    return passages


def _short_parts(sentence: str) -> Iterator[list[str]]:
    """A table or a list can go on for a whole page without a full stop."""
    part: list[str] = []
    for word in re.findall(rf"\S{{1,{_LONGEST_WORD}}}", sentence):
        if part and _too_long([*part, word]):
            yield part
            part = []
        part.append(word)
    if part:
        yield part


def _too_long(words: list[str]) -> bool:
    return len(words) > PASSAGE_WORDS or len(" ".join(words).encode()) > PASSAGE_BYTES
