"""Tests against the real model. Run them with: pytest -m live

They check what a pretend Ollama cannot: that the real model answers directly,
remembers the conversation and keeps its reasoning out of the reply.
"""

import pytest
from fastapi.testclient import TestClient

from backend.config.settings import Settings
from backend.main import create_app
from tests.conftest import BASE_URL, read_events

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def live_client(tmp_path_factory):
    settings = Settings(
        max_reply_tokens=120,  # Long enough to prove the point, and quicker.
        database=tmp_path_factory.mktemp("live") / "jarvis.db",  # Never the real one.
    )
    with TestClient(create_app(settings), base_url=BASE_URL) as client:
        health = client.get("/health/ollama").json()
        if health["status"] != "ok":
            pytest.skip(f"{health['message']} {health['hint']}")
        yield client


def test_remembers_across_turns(live_client):
    first = live_client.post(
        "/api/chat", json={"message": "My name is Asha and my favourite fruit is mango."}
    ).json()
    question = {
        "message": "What is my name and my favourite fruit?",
        "conversation_id": first["conversation_id"],
    }
    second = live_client.post("/api/chat", json=question).json()
    assert "asha" in second["reply"].lower()
    assert "mango" in second["reply"].lower()


def test_saved_fact_is_used_in_another_conversation(live_client):
    first = live_client.post("/api/chat", json={"message": "Remember that my cat is called Biscuit"})
    assert first.json()["saved_memory"]["text"] == "my cat is called Biscuit"
    second = live_client.post("/api/chat", json={"message": "What is my cat called?"}).json()
    assert second["conversation_id"] != first.json()["conversation_id"]
    assert "Biscuit" in second["reply"]


def test_long_request_is_answered_directly(live_client):
    """Asking for length once made the model reason until nothing was left for the answer."""
    question = {"message": "Write a long story about a lighthouse, at least 400 words."}
    kinds = []
    with live_client.stream("POST", "/api/chat/stream", json=question) as response:
        for line in response.iter_lines():
            if line.startswith("event: "):
                kinds.append(line.removeprefix("event: "))
    assert kinds.count("token") > 50
    assert kinds[-1] == "done"


def test_streams_a_direct_answer_without_reasoning(live_client):
    question = {"message": "What is the capital of France? Answer in one short sentence."}
    events = read_events(live_client.post("/api/chat/stream", json=question).text)
    names = [name for name, _ in events]
    assert names[0] == "start"
    assert names[-1] == "done"
    assert names.count("token") > 1
    done = events[-1][1]
    assert "Paris" in done["reply"]
    assert done["thinking"] == ""
    assert len(done["reply"]) < 200, "Looks like reasoning leaked into the reply"
