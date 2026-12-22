from datetime import date

import pytest
from pydantic import ValidationError

from backend.config.prompts import system_prompt
from backend.config.settings import PROJECT_ROOT, Settings
from backend.models.conversation import Message
from backend.models.memory import Preferences
from backend.services.context import first_visible_message
from backend.services.memory import fact_to_remember
from backend.services.tokens import estimate_tokens


def turns(count: int, size: int = 300) -> list[Message]:
    return [Message(role, "x" * size) for _ in range(count) for role in ("user", "assistant")]


def test_short_history_is_sent_whole():
    assert first_visible_message(turns(3), start=0, budget=10_000) == 0


def test_long_history_is_cut_to_half_so_the_next_turns_keep_the_same_start():
    messages = turns(10)
    cost = estimate_tokens("x" * 300)
    budget = cost * 12
    start = first_visible_message(messages, start=0, budget=budget)
    assert start == 14  # Six messages left: half of the twelve that fit.
    assert first_visible_message(messages + turns(2), start, budget) == start


def test_history_with_no_room_is_left_out():
    assert first_visible_message(turns(2), start=0, budget=0) == 4


def test_tokens_are_counted_by_bytes():
    assert estimate_tokens("அ" * 30) > estimate_tokens("a" * 30) * 2


def test_settings_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("JARVIS_MODEL", "llama3:8b")
    monkeypatch.setenv("JARVIS_PORT", "9000")
    settings = Settings(_env_file=None)
    assert (settings.model, settings.port) == ("llama3:8b", 9000)


def test_context_too_small_for_the_reply_is_refused():
    with pytest.raises(ValidationError, match="JARVIS_CONTEXT_TOKENS is too small"):
        Settings(_env_file=None, context_tokens=1024)


def test_example_env_file_matches_the_defaults():
    assert Settings(_env_file=".env.example") == Settings(_env_file=None)


@pytest.mark.parametrize(
    ("message", "fact"),
    [
        ("Remember that I am vegetarian.", "I am vegetarian."),
        ("please remember that  the shop opens at 9\nThanks", "the shop opens at 9"),
        ("Hey JARVIS, remember: rent is due on the 5th", "rent is due on the 5th"),
        ("Remember this: call Meena", "call Meena"),
        ("remember I'm allergic to nuts", "I'm allergic to nuts"),
        ("Remember my sister's name is Meena", "my sister's name is Meena"),
        ("Can you remember that my exam is on Friday?", "my exam is on Friday"),
        ("Jarvis, could you please remember that I like tea", "I like tea"),
        ("Remember this:\nmy train leaves at 9.45", "my train leaves at 9.45"),
        # Only the first sentence, because the rest is often a request:
        ("Remember that I like tea. What should I drink?", "I like tea."),
        ("Remember that I like tea! Suggest a snack.", "I like tea!"),
        ("Remember that I like tea\nWhat should I drink?", "I like tea"),
        ("Can you remember that I like tea? And say hello.", "I like tea"),
        ("Remember that Dr. A. Rao sees me at 5 p.m. on Friday. Ok?", "Dr. A. Rao sees me at 5 p.m. on Friday."),
        # Not a request to save something:
        ("Can you remember that film?", None),
        ("Remember the Titans is a good film", None),
        ("Remember that film we talked about?", None),
        ("Remember that film? I loved it.", None),
        ("Do you remember that I am vegetarian?", None),
        ("Can you remember my name?", None),
        ("I remember that day", None),
        ("Remember that", None),
        ("remembering my school days", None),
    ],
)
def test_facts_to_remember_are_recognised(message, fact):
    assert fact_to_remember(message) == fact


def test_user_text_is_never_read_as_a_template():
    prompt = system_prompt(date(2026, 1, 2), Preferences(name="{today}"), ["{0} {oops}"], "{x}")
    assert "{today}" in prompt and "{0} {oops}" in prompt and "{x}" in prompt
    assert "Friday, 2 January 2026" in prompt


def test_relative_database_path_starts_at_the_project():
    settings = Settings(_env_file=None, database="somewhere/my.db")
    assert settings.database == PROJECT_ROOT / "somewhere" / "my.db"
