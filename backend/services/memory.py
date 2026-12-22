"""What JARVIS knows about you, in every conversation."""

import re

from backend.config.settings import Settings
from backend.database.memory_store import MemoryStore
from backend.errors import MemoryFull, MemoryTooLong
from backend.models.memory import MAX_FACT_CHARS, Memory, Preferences
from backend.services.tokens import estimate_tokens

_GREETING = r"(?:(?:hey|ok|okay|please|jarvis)[\s,]+)*"
_ABOUT_ME = r"(?=(?:i|my|we|our)\b)"
# "Remember that I am vegetarian", "Please remember: the shop opens at 9" and
# "Remember my sister's name is Meena", but not "Remember the Titans is a film".
_REMEMBER = re.compile(
    rf"{_GREETING}remember\s*(?:\bthat\b[\s,:]*|\bthis\s*:\s*|:\s*|{_ABOUT_ME})",
    re.IGNORECASE,
)
# "Can you remember that my exam is on Friday?", but not "Can you remember my name?".
_CAN_YOU_REMEMBER = re.compile(
    rf"{_GREETING}(?:can|could|will|would) you (?:please )?remember that\s+{_ABOUT_ME}",
    re.IGNORECASE,
)
_SENTENCE_END = re.compile(r"[.!?]+(?=\s)|\n")
# A dot after one of these, or after a single letter, does not end the sentence.
_ABBREVIATIONS = {"dr", "mr", "mrs", "ms", "prof", "st", "no", "rs", "vs", "e.g", "i.e", "a.m", "p.m"}


def fact_to_remember(message: str) -> str | None:
    """The fact in a message such as "Remember that ...", or None.

    This is a fixed rule and not a decision by the model, so it is instant, it always works
    the same way, and JARVIS never saves anything you did not ask it to save. Only the first
    sentence is saved, because the next one is often a request: "Remember that I like tea.
    What should I drink?"
    """
    message = message.strip()
    if start := _CAN_YOU_REMEMBER.match(message):
        return _first_sentence(message[start.end() :]).rstrip("? ") or None
    if start := _REMEMBER.match(message):
        fact = _first_sentence(message[start.end() :])
        return None if fact.endswith("?") else fact or None
    return None


def _first_sentence(text: str) -> str:
    for end in _SENTENCE_END.finditer(text):
        words = text[: end.start()].split()
        last_word = words[-1].lower().lstrip("(") if words else ""
        if end[0] == "." and (len(last_word) == 1 or last_word in _ABBREVIATIONS):
            continue
        text = text[: end.end()]
        break
    return " ".join(text.split())


class MemoryService:
    def __init__(self, settings: Settings, store: MemoryStore) -> None:
        self._settings = settings
        self._store = store

    @property
    def preferences(self) -> Preferences:
        return self._store.preferences()

    def save_preferences(self, preferences: Preferences) -> None:
        self._store.save_preferences(preferences)

    def facts(self) -> list[Memory]:
        return self._store.facts()

    def facts_for_model(self) -> list[str]:
        """The facts that fit. The limit can shrink if JARVIS_CONTEXT_TOKENS is lowered."""
        room = self._settings.memory_tokens
        fitting = []
        for fact in reversed(self.facts()):  # Prefer the newest.
            room -= estimate_tokens(fact.text)
            if room < 0:
                break
            fitting.append(fact.text)
        return fitting[::-1]

    def check(self, text: str) -> None:
        """Raise an error if this fact cannot be saved."""
        if len(text) > MAX_FACT_CHARS:
            raise MemoryTooLong(
                f"That is too long to remember: {len(text)} characters, "
                f"and the limit is {MAX_FACT_CHARS}.",
                "Shorten it, or save it as separate facts.",
            )
        used = sum(estimate_tokens(fact.text) for fact in self.facts())
        if not self._find(text) and used + estimate_tokens(text) > self._settings.memory_tokens:
            raise MemoryFull(
                "JARVIS's memory is full.",
                "Open Memory and remove a fact you no longer need.",
            )

    def remember(self, text: str) -> tuple[Memory, bool]:
        """Save a fact. Returns it, and whether it is new."""
        self.check(text)
        if known := self._find(text):
            return known, False
        return self._store.add(text), True

    def forget(self, memory_id: int) -> None:
        self._store.delete(memory_id)

    def _find(self, text: str) -> Memory | None:
        return next((f for f in self.facts() if f.text.casefold() == text.casefold()), None)
