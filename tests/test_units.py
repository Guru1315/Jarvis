import pytest
from pydantic import ValidationError

from backend.config.settings import Settings
from backend.database.conversation_store import InMemoryConversationStore
from backend.errors import ConversationNotFound
from backend.models.conversation import Message
from backend.services.context import estimate_tokens, first_visible_message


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


def test_store_forgets_the_least_recently_used():
    store = InMemoryConversationStore(max_conversations=2)
    first, second = store.create(), store.create()
    store.add_turn(first, "Hi", "Hello")  # Now the second one is the oldest.
    third = store.create()
    assert store.get(first.id) is first
    assert store.get(third.id) is third
    with pytest.raises(ConversationNotFound):
        store.get(second.id)


def test_store_keeps_a_conversation_that_is_being_answered():
    store = InMemoryConversationStore(max_conversations=1)
    busy = store.create()
    busy.busy = True
    newest = store.create()
    assert store.get(busy.id) is busy
    assert store.get(newest.id) is newest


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
