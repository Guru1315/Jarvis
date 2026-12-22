"""Facts, preferences and notes: what the model is told besides the conversation."""

import asyncio

import pytest

from backend.config.prompts import NOTES_REQUEST
from backend.models.schemas import ChatRequest
from tests.conftest import answer, read_events
from tests.test_chat import say, sent


def instructions(ollama):
    return ollama.chat_requests[-1]["messages"][0]["content"]


def facts(client):
    return [item["text"] for item in client.get("/api/memories").json()]


# --- Facts ---------------------------------------------------------------------


def test_remembered_fact_is_known_in_every_conversation(client, ollama):
    body = say(client, "Remember that I am vegetarian").json()
    assert body["saved_memory"]["text"] == "I am vegetarian"
    assert "I am vegetarian" in instructions(ollama)  # So the model can confirm it truthfully.

    assert say(client, "Suggest a dinner").json()["saved_memory"] is None
    assert "I am vegetarian" in instructions(ollama)
    assert sent(ollama) == [("user", "Suggest a dinner")]


def test_stream_announces_a_saved_fact_first(client):
    text = client.post("/api/chat/stream", json={"message": "Remember: tea at 4"}).text
    events = read_events(text)
    assert [name for name, _ in events[:3]] == ["start", "memory", "token"]
    assert events[1][1]["text"] == "tea at 4"


def test_a_request_after_the_fact_is_answered_but_not_saved(client, ollama):
    body = say(client, "Remember that I like tea. Suggest a snack.").json()
    assert body["saved_memory"]["text"] == "I like tea."
    assert "Remember that I like tea. Suggest a snack." in sent(ollama)[-1]
    say(client, "Hello")
    assert "Suggest a snack" not in instructions(ollama)


def test_same_fact_is_saved_once(client):
    say(client, "Remember that I like tea")
    assert say(client, "remember that i like TEA").json()["saved_memory"] is None
    first = client.post("/api/memories", json={"text": "  I like\n tea "})
    assert first.status_code == 201
    assert facts(client) == ["I like tea"]


def test_forgotten_fact_is_gone(client, ollama):
    memory = say(client, "Remember that I like tea").json()["saved_memory"]
    assert client.delete(f"/api/memories/{memory['id']}").status_code == 204
    assert client.delete(f"/api/memories/{memory['id']}").status_code == 404
    say(client, "Hi")
    assert "I like tea" not in instructions(ollama)


def test_nothing_is_saved_when_ollama_is_down(client, ollama):
    ollama.installed = []
    assert say(client, "Remember that I like tea").status_code == 503
    assert facts(client) == []
    assert client.app.state.database.read("SELECT count(*) FROM conversations") == [(0,)]


@pytest.mark.parametrize("text", ["", "   ", "x" * 301])
def test_invalid_fact(client, text):
    assert client.post("/api/memories", json={"text": text}).status_code == 422


def test_fact_that_is_too_long_is_refused_before_the_reply(client, ollama):
    response = say(client, "Remember that " + "x" * 301)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "memory_too_long"
    assert ollama.chat_requests == []


def test_full_memory_is_reported_and_always_leaves_room_to_talk(client, ollama, settings):
    for number in range(100):
        response = client.post("/api/memories", json={"text": f"{number} " + "x" * 250})
        if response.status_code != 201:
            break
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "memory_full"
    assert say(client, "Remember that I like tea" + "a" * 200).status_code == 409
    # A known fact is not a new one, so this is no problem.
    assert client.post("/api/memories", json={"text": facts(client)[0]}).status_code == 201
    assert say(client, "x" * settings.max_message_chars).status_code == 200

    # After lowering the limit, the newest facts that fit are used.
    settings.context_tokens = 2000
    say(client, "Hi")
    assert facts(client)[-1] in instructions(ollama)
    assert facts(client)[0] not in instructions(ollama)


# --- Preferences -----------------------------------------------------------------


def test_preferences_shape_the_instructions(client, ollama):
    assert client.get("/api/preferences").json() == {"name": "", "reply_length": "normal"}
    say(client, "Hi")
    assert "called" not in instructions(ollama)

    wanted = {"name": " Asha ", "reply_length": "short"}
    saved = client.put("/api/preferences", json=wanted).json()
    assert saved == {"name": "Asha", "reply_length": "short"}
    assert client.get("/api/preferences").json() == saved
    say(client, "Hi")
    assert "wants to be called Asha" in instructions(ollama)
    assert "one or two short sentences" in instructions(ollama)


@pytest.mark.parametrize("wrong", [{"name": "x" * 61}, {"reply_length": "endless"}])
def test_invalid_preferences(client, wrong):
    assert client.put("/api/preferences", json=wrong).status_code == 422


# --- Notes on long conversations ----------------------------------------------------


@pytest.fixture
def small_context(settings):
    settings.context_tokens = 2000
    settings.max_reply_tokens = 100
    settings.think_tokens = 100


def talk(client, count, conversation_id=None):
    for number in range(count):
        body = say(client, f"{number} " + "x" * 600, conversation_id=conversation_id).json()
        conversation_id = body["conversation_id"]
        client.portal.call(wait_for_notes, client.app.state.notes)
    return conversation_id


async def wait_for_notes(keeper):
    await keeper._task


def test_long_conversation_gets_notes(client, ollama, small_context):
    conversation_id = talk(client, 3)
    assert ollama.notes_requests == []  # Not needed yet.
    talk(client, 3, conversation_id)
    assert len(ollama.notes_requests) == 1

    # The request continues the conversation as the model already knows it.
    request = ollama.notes_requests[0]["messages"]
    assert request[1]["content"].startswith("0 ")
    assert request[-2] == {"role": "user", "content": NOTES_REQUEST}

    saved = client.get(f"/api/conversations/{conversation_id}").json()
    assert saved["notes"] == "- The user likes tea"
    assert len(saved["messages"]) == 12  # Nothing is thrown away.
    assert NOTES_REQUEST not in str(saved["messages"])

    # The model reads the shortened conversation at once, so the next reply starts fast.
    warm_ups = [r for r in ollama.chat_requests if r["options"]["num_predict"] == 1]
    assert len(warm_ups) == 1
    assert "- The user likes tea" in warm_ups[0]["messages"][0]["content"]

    say(client, "What do I like?", conversation_id=conversation_id)
    assert "- The user likes tea" in instructions(ollama)
    assert sent(ollama)[0] == tuple(
        saved["messages"][saved["context_start"]][key] for key in ("role", "content")
    )
    assert saved["context_start"] > 0


def test_broken_notes_change_nothing(client, ollama, small_context):
    ollama.notes_reply = [{"error": "out of memory"}]
    conversation_id = talk(client, 6)
    saved = client.get(f"/api/conversations/{conversation_id}").json()
    assert ollama.notes_requests
    assert saved["notes"] == ""
    assert say(client, "Still there?", conversation_id=conversation_id).status_code == 200


def test_unfinished_last_line_of_notes_is_left_out(client, ollama, small_context):
    ollama.notes_reply = answer("- Likes tea\n- Lives in Mad", done_reason="length")
    conversation_id = talk(client, 6)
    assert client.get(f"/api/conversations/{conversation_id}").json()["notes"] == "- Likes tea"


def test_new_message_stops_the_notes(client, ollama, small_context):
    conversation_id = talk(client, 3)
    keeper = client.app.state.notes
    service = client.app.state.chat_service

    async def interrupt():
        waiting = asyncio.create_task(asyncio.sleep(60))
        keeper._task = waiting  # Notes that would take a minute.
        turn = await service.prepare(ChatRequest(message="Hi", conversation_id=conversation_id))
        reply = await service.reply_in_full(turn)
        return reply.reply, waiting.cancelled()

    assert client.portal.call(interrupt) == ("Hello there!", True)
