"""Finds the passages that belong to a question.

Two ways of searching are combined. A small model compares meanings, so that "How much holiday
do I get?" finds "annual leave". A word index finds exact names, numbers and codes, which the
model tends to miss. The word index also works alone, if the model is missing or not ready yet.
"""

import logging
import math
import re
from array import array
from collections.abc import Sequence

from backend.config.settings import Settings
from backend.database.document_store import DocumentStore
from backend.errors import JarvisError
from backend.models.document import Passage
from backend.services.ollama_client import OllamaClient
from backend.services.tokens import estimate_tokens

logger = logging.getLogger(__name__)

# How much the search by words counts next to the search by meaning.
WORDS_WEIGHT = 0.5
# The usual value for combining lists: the first places count the most, but not everything.
RANK_OFFSET = 60

# Words that are in almost every passage and say nothing about the topic.
_COMMON_WORDS = frozenset(
    "a about am an and any are as at be been by can could did do does for from get had has have "
    "he her his how i if in is it its long many may me much must my no not of on or our she "
    "should so tell than that the their them there they this to us was we were what when where "
    "which who whom whose why will with would you your".split()
)


def to_bytes(vector: Sequence[float]) -> bytes:
    """Pack a vector for the database: four bytes for each number."""
    return array("f", vector).tobytes()


class DocumentSearch:
    def __init__(self, settings: Settings, store: DocumentStore, ollama: OllamaClient) -> None:
        self._settings = settings
        self._store = store
        self._ollama = ollama

    async def find(
        self, question: str, previous: str, document_ids: Sequence[int], budget: int
    ) -> list[Passage]:
        """The best passages that fit in this many tokens, in reading order.

        "And in Mumbai?" says little without the question before it, so that one helps to search.
        """
        everything = self._store.passages(document_ids)
        if sum(estimate_tokens(passage.text) for passage in everything) <= budget:
            return everything  # A short document. No need to search.

        rankings = [(self._store.with_words(important_words(question), document_ids), WORDS_WEIGHT)]
        questions = [question, f"{previous} {question}"] if previous else [question]
        by_meaning = await self._by_meaning(questions, document_ids)
        rankings += [(ranking, 1) for ranking in by_meaning]
        if previous and not by_meaning:
            earlier = self._store.with_words(important_words(previous), document_ids)
            rankings.append((earlier, WORDS_WEIGHT))

        # Without any match, the start of the document is the best guess.
        order = combine(rankings) or [passage.id for passage in everything]
        by_id = {passage.id: passage for passage in everything}
        chosen = []
        for passage_id in order:
            budget -= estimate_tokens(by_id[passage_id].text)
            if budget < 0:
                break
            chosen.append(by_id[passage_id])
        return sorted(chosen, key=lambda passage: (passage.document_id, passage.id))

    async def _by_meaning(
        self, questions: Sequence[str], document_ids: Sequence[int]
    ) -> list[list[int]]:
        """For each question, the passages with the closest meaning first."""
        stored = self._store.vectors(document_ids)
        if not stored:
            return []
        settings = self._settings
        try:
            asked = await self._ollama.embed(
                settings.search_model,
                [settings.search_prefix + question for question in questions],
                settings.keep_alive,
            )
        except JarvisError as error:
            logger.warning("Searching by words only: %s", type(error).__name__)
            return []
        passages = [(passage_id, _from_bytes(vector)) for passage_id, vector in stored]
        rankings = []
        for vector in asked:
            # Every vector has the length 1. The sum of the products is then the likeness.
            likeness = {id: math.sumprod(vector, other) for id, other in passages}
            rankings.append(sorted(likeness, key=likeness.__getitem__, reverse=True))
        return rankings


def important_words(question: str) -> list[str]:
    words = (re.sub(r"^\W+|\W+$", "", word) for word in question.split())
    return [word for word in words if word and word.casefold() not in _COMMON_WORDS]


def combine(rankings: Sequence[tuple[Sequence[int], float]]) -> list[int]:
    """Make one list out of several. What is near the top of more than one list comes first."""
    points: dict[int, float] = {}
    for ranking, weight in rankings:
        for place, passage_id in enumerate(ranking):
            points[passage_id] = points.get(passage_id, 0) + weight / (RANK_OFFSET + place)
    return sorted(points, key=points.__getitem__, reverse=True)


def _from_bytes(data: bytes) -> array:
    vector = array("f")
    vector.frombytes(data)
    return vector
