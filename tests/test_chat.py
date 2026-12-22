from contextlib import aclosing

import httpx2
import pytest

from backend.config.prompts import QUICK_REPLY_THOUGHT
from backend.errors import ConversationBusy
from backend.models.schemas import ChatRequest
from tests.conftest import answer, read_events


def say(client, message, **extra):
    return client.post("/api/chat", json={"message": message, **extra})


def sent(ollama, index=-1):
    """The (role, content) pairs sent to the model, without the instructions."""
    messages = ollama.chat_requests[index]["messages"]
    assert messages[0]["role"] == "system"
    return [(m["role"], m["content"]) for m in messages[1:] if "thinking" not in m]


# --- Conversation -----------------------------------------------------------


def test_reply(client, ollama):
    response = say(client, "Hi")
    assert response.status_code == 200
    body = response.json()
    assert body["reply"] == "Hello there!"
    assert body["truncated"] is False
    assert sent(ollama) == [("user", "Hi")]


def test_remembers_earlier_turns(client, ollama):
    ollama.replies = [answer("Nice to meet you, Asha!"), answer("Your name is Asha.")]
    first = say(client, "My name is Asha").json()
    second = say(client, "What is my name?", conversation_id=first["conversation_id"]).json()

    assert second["conversation_id"] == first["conversation_id"]
    assert second["stats"]["history_messages"] == 2
    assert sent(ollama) == [
        ("user", "My name is Asha"),
        ("assistant", "Nice to meet you, Asha!"),
        ("user", "What is my name?"),
    ]


def test_conversations_do_not_mix(client, ollama):
    first = say(client, "My secret is 42").json()
    second = say(client, "Hello").json()
    assert first["conversation_id"] != second["conversation_id"]
    assert sent(ollama) == [("user", "Hello")]


def test_read_and_delete_conversation(client):
    url = f"/api/conversations/{say(client, 'Hi').json()['conversation_id']}"
    messages = client.get(url).json()["messages"]
    assert [(m["role"], m["content"]) for m in messages] == [
        ("user", "Hi"),
        ("assistant", "Hello there!"),
    ]
    assert client.delete(url).status_code == 204
    assert client.get(url).status_code == 404
    assert client.delete(url).status_code == 404


def test_list_shows_the_latest_conversation_first(client, ollama):
    first = say(client, "Tell me   about\ntea").json()["conversation_id"]
    second = say(client, "x" * 200).json()["conversation_id"]
    listed = client.get("/api/conversations").json()
    assert [item["id"] for item in listed] == [second, first]
    assert listed[1]["title"] == "Tell me about tea"
    assert len(listed[0]["title"]) == 60

    say(client, "More", conversation_id=first)
    assert client.get("/api/conversations").json()[0]["id"] == first


def test_list_leaves_out_conversations_without_messages(client, ollama):
    ollama.replies = [[{"error": "out of memory"}]]
    assert say(client, "Hi").status_code == 502
    assert client.get("/api/conversations").json() == []


def test_long_conversation_drops_oldest_messages(client, ollama, settings):
    settings.context_tokens = 1500
    settings.max_reply_tokens = 100
    conversation_id = say(client, "first " + "x" * 900).json()["conversation_id"]
    for number in range(6):
        say(client, f"{number} " + "x" * 900, conversation_id=conversation_id)

    messages = sent(ollama)
    assert messages[0][0] == "user"  # History starts with a question, not half a turn.
    assert not any("first" in content for _, content in messages)
    assert messages[-1][1].startswith("5 ")
    # Nothing is lost: the full conversation is still stored.
    stored = client.get(f"/api/conversations/{conversation_id}").json()["messages"]
    assert len(stored) == 14


# --- How the model is asked --------------------------------------------------


def test_model_that_always_thinks_gets_a_finished_thought(client, ollama):
    say(client, "Hi")
    request = ollama.chat_requests[0]
    assert request["think"] is True
    assert request["messages"][-1] == {
        "role": "assistant",
        "content": "\n",
        "thinking": f"\n{QUICK_REPLY_THOUGHT}\n",
    }


def test_model_that_starts_reasoning_again_is_asked_again(client, ollama):
    ollama.replies = [answer(thinking=("wait ",) * 200), answer("Once upon a time")]
    body = say(client, "Write a story").json()
    assert body["reply"] == "Once upon a time"
    assert body["thinking"] == ""  # Nobody asked for reasoning, so it is not shown.
    assert len(ollama.chat_requests) == 2
    assert ollama.chat_requests[1]["messages"][-1]["thinking"].count("wait") == 24


def test_model_that_never_answers_is_reported(client, ollama):
    ollama.replies = [answer(thinking=("wait ",) * 200)] * 3
    response = say(client, "Write a story")
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "ollama_failed"
    assert len(ollama.chat_requests) == 3


def test_model_with_optional_thinking_has_it_switched_off(client, ollama):
    ollama.model_details = {"thinking": {"values": [True, False]}}
    say(client, "Hi")
    assert ollama.chat_requests[0]["think"] is False
    assert ollama.chat_requests[0]["messages"][-1]["role"] == "user"


@pytest.mark.parametrize("details", [{"thinking": {"values": [False]}}, {"capabilities": []}])
def test_model_without_thinking_is_asked_plainly(client, ollama, details):
    ollama.model_details = details
    assert say(client, "Hi", think=True).status_code == 200
    assert "think" not in ollama.chat_requests[0]


def test_reasoning_is_kept_apart_from_the_reply(client, ollama):
    ollama.replies = [answer("84 rupees", thinking=("7 times ", "12 is 84"))]
    body = say(client, "7 pens at 12 rupees?", think=True).json()
    assert body["reply"] == "84 rupees"
    assert body["thinking"] == "7 times 12 is 84"
    say(client, "Thanks", conversation_id=body["conversation_id"])
    assert "7 times" not in str(ollama.chat_requests[-1]["messages"])


def test_endless_reasoning_is_stopped_and_answered(client, ollama, settings):
    settings.think_tokens = 16
    ollama.replies = [answer(thinking=("hmm ",) * 50), answer("Final answer")]
    body = say(client, "Hard question", think=True).json()
    assert body["reply"] == "Final answer"
    assert body["thinking"].count("hmm") == 16
    handover = ollama.chat_requests[1]["messages"][-1]["thinking"]
    assert handover.count("hmm") == 16
    assert handover.endswith(f"{QUICK_REPLY_THOUGHT}\n")


def test_reply_at_the_length_limit_is_marked(client, ollama):
    ollama.replies = [answer("Once upon a", done_reason="length")]
    assert say(client, "Tell a story").json()["truncated"] is True


# --- Invalid input -----------------------------------------------------------


@pytest.mark.parametrize("body", [{}, {"message": ""}, {"message": "  \n "}, {"message": 5}])
def test_invalid_message(client, ollama, body):
    response = client.post("/api/chat", json=body)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_input"
    assert ollama.chat_requests == []


def test_broken_json(client):
    response = client.post(
        "/api/chat", content="{oops", headers={"content-type": "application/json"}
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_input"


def test_message_too_long(client):
    response = say(client, "x" * 4001)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "message_too_long"


def test_message_that_would_not_fit_the_context(client):
    # Under the character limit, but this script needs several bytes per letter.
    response = say(client, "அ" * 3900)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "message_too_long"


def test_unknown_conversation(client):
    response = say(client, "Hi", conversation_id="nope")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "conversation_not_found"


def test_second_message_while_still_answering(client):
    conversation_id = say(client, "Hi").json()["conversation_id"]
    service = client.app.state.chat_service

    async def send_two():
        turn = await service.prepare(ChatRequest(message="1", conversation_id=conversation_id))
        async with aclosing(service.reply(turn)) as parts:
            await anext(parts)  # The first reply is now being written.
            with pytest.raises(ConversationBusy):
                await service.prepare(ChatRequest(message="2", conversation_id=conversation_id))

    client.portal.call(send_two)
    assert say(client, "Are you there?", conversation_id=conversation_id).status_code == 200


def test_unknown_page_uses_the_same_error_shape(client):
    assert client.get("/nope").json()["error"]["code"] == "http_404"


def test_other_host_names_are_refused(client):
    assert client.get("/health", headers={"host": "evil.example"}).status_code == 400


# --- Ollama trouble ----------------------------------------------------------


@pytest.mark.parametrize(
    ("problem", "status", "code"),
    [
        (httpx2.ConnectError("refused"), 503, "ollama_unavailable"),
        (httpx2.ConnectTimeout("slow"), 503, "ollama_unavailable"),
        (httpx2.ReadTimeout("slow"), 504, "ollama_timeout"),
    ],
)
@pytest.mark.parametrize("path", ["/api/chat", "/api/chat/stream"])
def test_ollama_not_answering(client, ollama, path, problem, status, code):
    ollama.connect_error = problem
    response = client.post(path, json={"message": "Hi"})
    assert response.status_code == status
    assert response.json()["error"]["code"] == code


def test_model_missing(client, ollama):
    ollama.installed = []
    response = say(client, "Hi")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "model_not_installed"
    assert response.json()["error"]["hint"] == "Install it with: ollama pull qwen3:4b"


PART = {"message": {"content": "Hel"}, "done": False}


@pytest.mark.parametrize(
    ("lines", "status", "code"),
    [
        ([PART, httpx2.ReadTimeout("slow")], 504, "ollama_timeout"),
        ([PART, httpx2.ReadError("gone")], 502, "ollama_failed"),
        ([PART, {"error": "out of memory"}], 502, "ollama_failed"),
        ([PART], 502, "ollama_failed"),
        ([b"not json"], 502, "ollama_failed"),
        (answer(), 502, "ollama_failed"),
    ],
    ids=["timeout", "connection lost", "error line", "cut short", "not json", "empty reply"],
)
def test_reply_that_breaks_is_reported_and_not_saved(client, ollama, lines, status, code):
    conversation_id = say(client, "Hi").json()["conversation_id"]
    ollama.replies = [lines]
    response = say(client, "Broken", conversation_id=conversation_id)
    assert response.status_code == status
    assert response.json()["error"]["code"] == code

    # The conversation still works, without a trace of the failed message.
    assert say(client, "Again", conversation_id=conversation_id).status_code == 200
    assert "Broken" not in str(ollama.chat_requests[-1]["messages"])


def test_unexpected_error_hides_details(client, monkeypatch):
    async def explode(*_):
        raise RuntimeError("private detail")

    monkeypatch.setattr(client.app.state.chat_service, "prepare", explode)
    response = say(client, "Hi")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert "private detail" not in response.text


# --- Streaming ----------------------------------------------------------------


def test_stream_sends_events_in_order(client, ollama):
    ollama.replies = [answer("\n\n", "வணக்கம்", " 😊", thinking=("Greet.",))]
    response = client.post("/api/chat/stream", json={"message": "Hi", "think": True})
    assert response.headers["content-type"].startswith("text/event-stream")
    events = read_events(response.text)
    assert [name for name, _ in events] == ["start", "thinking", "token", "token", "done"]
    assert events[-1][1]["reply"] == "வணக்கம் 😊"
    assert events[-1][1]["conversation_id"] == events[0][1]["conversation_id"]


def test_stream_that_breaks_ends_with_an_error_event(client, ollama):
    ollama.replies = [[PART, httpx2.ReadError("gone")]]
    events = read_events(client.post("/api/chat/stream", json={"message": "Hi"}).text)
    assert [name for name, _ in events] == ["start", "token", "error"]
    assert events[-1][1]["code"] == "ollama_failed"
    # The caller can retry in the same conversation.
    again = say(client, "Hi", conversation_id=events[0][1]["conversation_id"])
    assert again.status_code == 200


def leave_at_first(client, kind, **request):
    """Start a reply and leave when the first piece of this kind arrives."""
    service = client.app.state.chat_service

    async def start_and_leave():
        turn = await service.prepare(ChatRequest(message="Hi", **request))
        async with aclosing(service.reply(turn)) as parts:
            async for part in parts:
                if part.kind == kind:
                    break
        return turn.conversation_id

    return client.portal.call(start_and_leave)


def test_stopping_mid_reply_keeps_what_was_written(client, ollama):
    conversation_id = leave_at_first(client, "token")
    messages = client.get(f"/api/conversations/{conversation_id}").json()["messages"]
    assert [(m["content"], m["stopped"]) for m in messages] == [("Hi", False), ("Hello", True)]

    # The next message can refer to the part that was written.
    say(client, "Shorter please", conversation_id=conversation_id)
    assert sent(ollama) == [("user", "Hi"), ("assistant", "Hello"), ("user", "Shorter please")]


def test_stopping_before_the_answer_keeps_nothing(client, ollama):
    ollama.replies = [answer("Hello", thinking=("Let me think",))]
    conversation_id = leave_at_first(client, "thinking", think=True)
    assert client.get(f"/api/conversations/{conversation_id}").json()["messages"] == []
    assert say(client, "Hi", conversation_id=conversation_id).status_code == 200
