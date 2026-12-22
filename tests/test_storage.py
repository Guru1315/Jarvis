"""What is saved must survive a restart, and what is deleted must really be gone."""

import asyncio
import json
import sqlite3
from contextlib import aclosing, closing
from datetime import UTC, datetime, timedelta

import httpx2
import pytest
from fastapi.testclient import TestClient

from backend.database.conversation_store import ConversationStore
from backend.database.database import MIGRATIONS, Database
from backend.errors import StorageFailed
from backend.main import create_app
from backend.models.schemas import ChatRequest
from tests.conftest import BASE_URL, answer
from tests.test_chat import say, sent


@pytest.fixture
def start(settings, ollama):
    """Start JARVIS again and again with the same database file."""
    transport = httpx2.MockTransport(ollama.handle)
    return lambda: TestClient(
        create_app(settings, transport), base_url=BASE_URL, raise_server_exceptions=False
    )


@pytest.fixture
def database(settings):
    with closing(Database(settings.database)) as database:
        yield database


def test_conversation_continues_after_a_restart(start, ollama):
    with start() as client:
        conversation_id = say(client, "My name is Asha வணக்கம் 😊").json()["conversation_id"]
        before = client.get(f"/api/conversations/{conversation_id}").json()
    with start() as client:
        assert client.get(f"/api/conversations/{conversation_id}").json() == before
        assert client.get("/api/conversations").json()[0]["id"] == conversation_id
        say(client, "What is my name?", conversation_id=conversation_id)
    assert sent(ollama) == [
        ("user", "My name is Asha வணக்கம் 😊"),
        ("assistant", "Hello there!"),
        ("user", "What is my name?"),
    ]


def test_deleted_conversation_leaves_no_trace_in_the_file(client, settings):
    conversation_id = say(client, "The secret word is xylophone. " * 100).json()["conversation_id"]
    assert b"xylophone" in settings.database.read_bytes()
    client.delete(f"/api/conversations/{conversation_id}")
    for file in settings.database.parent.glob("jarvis.db*"):
        assert b"xylophone" not in file.read_bytes()


def test_conversation_deleted_while_answering_stays_deleted(client):
    conversation_id = say(client, "Hi").json()["conversation_id"]
    store = client.app.state.store
    conversation = store.get(conversation_id)
    client.delete(f"/api/conversations/{conversation_id}")
    store.add_turn(conversation, "Are you there?", "Yes")
    assert client.get("/api/conversations").json() == []
    assert client.get(f"/api/conversations/{conversation_id}").status_code == 404


def test_half_a_turn_is_never_saved(database):
    store = ConversationStore(database)
    conversation = store.create()
    store.add_turn(conversation, "First", "Answer")
    with pytest.raises(StorageFailed):
        store.add_turn(conversation, "Second", None)  # The database refuses an empty answer.
    assert [m.content for m in store.get(conversation.id).messages] == ["First", "Answer"]
    assert store.list_recent()[0].title == "First"


def test_search_finds_conversations_with_all_words(client, ollama):
    ollama.replies = [answer("Try ragi cookies"), answer("100% cotton_shirt"), answer("Hello")]
    for message in ("What can I bake?", "What should I wear?", "ragi"):
        say(client, message)

    def titles(search):
        found = client.get("/api/conversations", params={"search": search}).json()
        return [item["title"] for item in found]

    assert titles("RAGI") == ["ragi", "What can I bake?"]
    assert titles("cookies bake") == ["What can I bake?"]
    assert titles("0% cotton_") == ["What should I wear?"]
    assert titles("%") == ["What should I wear?"]  # The character itself, not "anything".
    assert titles("missing") == []
    assert len(client.get("/api/conversations", params={"limit": 2}).json()) == 2
    assert client.get("/api/conversations", params={"limit": 0}).status_code == 422


def test_unanswered_conversations_are_cleared_after_a_day(database):
    store = ConversationStore(database)
    old, new, used = store.create(), store.create(), store.create()
    store.add_turn(used, "Hi", "Hello")
    long_ago = (datetime.now(UTC) - timedelta(days=2)).isoformat(timespec="microseconds")
    with database.transaction() as connection:
        connection.execute(
            "UPDATE conversations SET created_at = ? WHERE id IN (?, ?)",
            (long_ago, old.id, used.id),
        )
    ConversationStore(database)
    left = {id for (id,) in database.read("SELECT id FROM conversations")}
    assert left == {new.id, used.id}


def test_failed_save_is_reported(client, monkeypatch):
    def disk_full(*_, **__):
        raise StorageFailed("JARVIS cannot use its database: disk is full.")

    monkeypatch.setattr(client.app.state.store, "add_turn", disk_full)
    response = say(client, "Hi")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "storage_failed"


# --- The database file ----------------------------------------------------------


def test_new_file_gets_the_latest_version(database):
    assert database.read("PRAGMA user_version") == [(len(MIGRATIONS),)]
    assert database.read("PRAGMA integrity_check") == [("ok",)]


def test_interrupted_update_of_the_file_is_undone(settings, monkeypatch):
    Database(settings.database).close()
    broken = "CREATE TABLE half (x INT); CREATE TABLE half (x INT)"
    monkeypatch.setattr("backend.database.database.MIGRATIONS", (*MIGRATIONS, broken))
    with pytest.raises(StorageFailed):
        Database(settings.database)
    monkeypatch.undo()
    with closing(Database(settings.database)) as database:
        assert database.read("SELECT name FROM sqlite_schema WHERE name = 'half'") == []


def test_file_from_a_newer_version_is_refused_and_not_changed(settings):
    with closing(sqlite3.connect(settings.database)) as connection:
        connection.execute("PRAGMA user_version = 999")
    before = settings.database.read_bytes()
    with pytest.raises(StorageFailed, match="newer version"):
        Database(settings.database)
    assert settings.database.read_bytes() == before


def test_file_that_is_no_database_is_refused_and_not_changed(settings):
    settings.database.write_text("My shopping list, not a database. " * 50)
    before = settings.database.read_bytes()
    with pytest.raises(StorageFailed, match="cannot use its database"):
        Database(settings.database)
    assert settings.database.read_bytes() == before


def test_use_after_closing_gives_a_clear_error(settings):
    database = Database(settings.database)
    database.close()
    with pytest.raises(StorageFailed):
        database.read("SELECT 1")
    with pytest.raises(StorageFailed), database.transaction():
        pass


def test_stopping_the_server_saves_the_words_so_far(settings, ollama):
    async def slow_stream(lines):
        try:
            yield json.dumps(lines[0]).encode() + b"\n"
            await asyncio.sleep(60)
        finally:
            await asyncio.sleep(0.05)  # Hanging up takes a moment.

    ollama._stream = slow_stream
    app = create_app(settings, httpx2.MockTransport(ollama.handle))

    async def stop_part_way():
        async with app.router.lifespan_context(app):
            service = app.state.chat_service
            turn = await service.prepare(ChatRequest(message="Hi"))
            begun = asyncio.Event()

            async def read():
                async with aclosing(service.reply(turn)) as parts:
                    async for _ in parts:
                        begun.set()

            reading = asyncio.create_task(read())
            await asyncio.wait_for(begun.wait(), 5)
            reading.cancel()  # The web server does this and closes JARVIS at once.
        await asyncio.wait([reading])
        return turn.conversation_id

    conversation_id = asyncio.run(stop_part_way())
    messages = ConversationStore(Database(settings.database)).get(conversation_id).messages
    assert [(m.content, m.stopped) for m in messages] == [("Hi", False), ("Hello", True)]
