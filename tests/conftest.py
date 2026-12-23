"""A pretend Ollama that speaks the real HTTP protocol, so tests are fast and repeatable."""

import json
import math
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx2
import pytest
from fastapi.testclient import TestClient

from backend.config.prompts import NOTES_REQUEST
from backend.config.settings import Settings
from backend.main import create_app

BASE_URL = "http://127.0.0.1:8000"


def answer(*pieces: str, thinking: tuple[str, ...] = (), done_reason: str = "stop") -> list[dict]:
    """The lines Ollama sends for one reply."""
    lines = [{"message": {"thinking": piece}, "done": False} for piece in thinking]
    lines += [{"message": {"content": piece}, "done": False} for piece in pieces]
    count = len(lines)
    done = {"message": {"content": ""}, "done": True, "done_reason": done_reason}
    return [*lines, done | {"prompt_eval_count": 20, "eval_count": count}]


# The pretend search model knows only these topics. Each one has its own place in the vector.
TOPICS = (("holiday", "leave", "vacation"), ("rent", "price"), ("dog", "puppy"), ("fire", "alarm"))


def meaning(text: str) -> list[float]:
    vector = [float(any(word in text.lower() for word in topic)) for topic in TOPICS] + [0.1]
    length = math.hypot(*vector)
    return [number / length for number in vector]


class FakeOllama:
    def __init__(self) -> None:
        self.installed = ["qwen3:4b", "snowflake-arctic-embed:s"]
        self.loaded: list[str] = []
        # qwen3:4b reports that it always thinks.
        self.model_details: dict = {"thinking": {"values": [True], "default": True}}
        self.replies: list[list] = []
        self.chat_requests: list[dict] = []
        # JARVIS's requests to itself for notes are kept apart from the real messages.
        self.notes_reply = answer("- The user likes tea")
        self.notes_requests: list[dict] = []
        # After taking notes, JARVIS lets the model read the shorter conversation once.
        self.warm_ups: list[dict] = []
        # For documents: the texts to turn into vectors, and the parts to take notes on.
        self.embed_requests: list[dict] = []
        self.part_requests: list[dict] = []
        self.part_reply: list = []
        self.connect_error: Exception | None = None

    async def handle(self, request: httpx2.Request) -> httpx2.Response:
        if self.connect_error:
            raise self.connect_error
        path = request.url.path
        if path == "/api/version":
            return httpx2.Response(200, json={"version": "0.40.25"})
        if path == "/api/tags":
            return httpx2.Response(200, json={"models": [{"name": n} for n in self.installed]})
        if path == "/api/ps":
            return httpx2.Response(200, json={"models": [{"name": n} for n in self.loaded]})
        body = json.loads(request.content)
        if body["model"] not in self.installed:
            return httpx2.Response(404, json={"error": f"model '{body['model']}' not found"})
        if path == "/api/show":
            return httpx2.Response(200, json=self.model_details)
        if path == "/api/embed":
            self.embed_requests.append(body)
            return httpx2.Response(200, json={"embeddings": [meaning(t) for t in body["input"]]})
        assert path == "/api/chat"
        if body["options"]["num_predict"] == 1:
            self.warm_ups.append(body)
            return httpx2.Response(200, content=self._stream(answer("Hi")))
        if any(m["content"].startswith("This is a part of the document") for m in body["messages"]):
            self.part_requests.append(body)
            lines = answer(f"- Note {len(self.part_requests)}")
            return httpx2.Response(200, content=self._stream(self.part_reply or lines))
        if any(message["content"] == NOTES_REQUEST for message in body["messages"]):
            self.notes_requests.append(body)
            return httpx2.Response(200, content=self._stream(self.notes_reply))
        self.chat_requests.append(body)
        lines = self.replies.pop(0) if self.replies else answer("Hello", " there!")
        return httpx2.Response(200, content=self._stream(lines))

    @staticmethod
    async def _stream(lines: list) -> AsyncIterator[bytes]:
        for line in lines:
            if isinstance(line, Exception):
                raise line
            yield (line if isinstance(line, bytes) else json.dumps(line).encode()) + b"\n"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    # Never let a personal .env change the test results, or a test touch real conversations.
    return Settings(
        _env_file=None, database=tmp_path / "jarvis.db", speech_model=tmp_path / "speech"
    )


@pytest.fixture
def ollama() -> FakeOllama:
    return FakeOllama()


@pytest.fixture
def client(settings: Settings, ollama: FakeOllama) -> Iterator[TestClient]:
    app = create_app(settings, httpx2.MockTransport(ollama.handle))
    with TestClient(app, base_url=BASE_URL, raise_server_exceptions=False) as test_client:
        yield test_client


def read_events(text: str) -> list[tuple[str, dict]]:
    """Parse a Server-Sent Events body into (name, data) pairs."""
    events = []
    for block in text.strip().split("\n\n"):
        name, data = block.split("\n", 1)
        events.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return events
