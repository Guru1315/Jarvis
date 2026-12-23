"""Finds the passages that say the same as an answer, so that you can check it.

Small models are good at using a passage and less good at saying where it was: in a first test,
qwen3:4b named a wrong page in one of six answers. A wrong page is worse than none, so the model
is not asked for it. JARVIS compares the words and numbers of the answer with the passages itself.
"""

import math
import re
from collections import Counter
from collections.abc import Sequence

from backend.models.document import Passage
from backend.services.document_search import important_words

MOST_PASSAGES = 3
# A further passage must add at least this much of what the first one had in common.
WORTH_ADDING = 0.2
# With less in common, the answer is probably about something else.
LEAST_IN_COMMON = 3

# How the model says that the documents have no answer. The instructions ask for these words.
_NOT_FOUND = re.compile(r"\b(?:could not|couldn['’]t|cannot|can['’]t|did not|didn['’]t) find\b")
_FIRST_SENTENCE = re.compile(r"[^.!?\n]*")


def find_evidence(answer: str, passages: Sequence[Passage]) -> tuple[Passage, ...]:
    if _NOT_FOUND.search(_FIRST_SENTENCE.match(answer.strip().casefold())[0]):
        return ()  # There is nothing to check.
    said = _terms(answer)
    shared = {passage.id: _terms(passage.text) & said for passage in passages}
    frequency = Counter(term for terms in shared.values() for term in terms)
    # A word in every passage proves nothing. A number that is only in one proves a lot.
    weight = {
        term: math.log(1 + len(passages) / count) * (2 if term[0].isdigit() else 1)
        for term, count in frequency.items()
    }
    chosen: list[Passage] = []
    first = 0.0
    while len(chosen) < min(MOST_PASSAGES, len(passages)):
        gains = {id: sum(map(weight.__getitem__, terms)) for id, terms in shared.items()}
        best = max(passages, key=lambda passage: gains[passage.id])
        if not chosen and len(shared[best.id]) < min(LEAST_IN_COMMON, len(said)):
            break
        first = first or gains[best.id]
        if not first or gains[best.id] < first * WORTH_ADDING:
            break
        chosen.append(best)
        covered = shared[best.id]
        shared = {id: terms - covered for id, terms in shared.items()}
    return tuple(sorted(chosen, key=lambda passage: (passage.document_id, passage.id)))


def _terms(text: str) -> set[str]:
    """Numbers, and the first letters of words, so that "employee" also matches "employees"."""
    words = important_words(re.sub(r"[^\w,.]+", " ", text).casefold())
    return {word if word[0].isdigit() else word[:6] for word in words}
