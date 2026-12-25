"""The password, the devices that are signed in, and the guard in front of everything."""

import asyncio
import logging
import sqlite3
import sys
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import httpx2
import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from pydantic import ValidationError

import backend.__main__ as start
from backend.config.logs import PrivateFormatter, set_up_logs
from backend.config.settings import Settings
from backend.database.access_store import AccessStore
from backend.database.database import Database
from backend.errors import TooManyAttempts, WrongPassword
from backend.main import create_app
from backend.services.access import Access, hash_password, name_device, password_matches
from tests.conftest import BASE_URL, FakeOllama

PASSWORD = "four random simple words"
QUICK = 2**4  # The real strength would make the tests slow.
PHONE = "laptop.tail1234.ts.net"
PHONE_BROWSER = (
    "Mozilla/5.0 (Linux; Android 16) AppleWebKit/537.36 Chrome/143.0 Mobile Safari/537.36"
)


def set_password(settings: Settings, password: str = PASSWORD) -> None:
    """Like scripts/set_password.py: another program, while JARVIS may be running."""
    database = Database(settings.database)
    AccessStore(database).save_password(hash_password(password, QUICK))
    database.close()


def open_client(settings: Settings, ollama: FakeOllama, url: str = BASE_URL) -> TestClient:
    app = create_app(settings, httpx2.MockTransport(ollama.handle))
    return TestClient(app, base_url=url, raise_server_exceptions=False)


def code(response: httpx2.Response) -> str:
    return response.json()["error"]["code"]


def sign_in(client: TestClient, password: str = PASSWORD, **headers) -> httpx2.Response:
    return client.post("/api/login", json={"password": password}, headers=headers)


@pytest.fixture
def locked(settings: Settings, ollama: FakeOllama) -> Iterator[TestClient]:
    set_password(settings)
    with open_client(settings, ollama) as client:
        yield client


@pytest.fixture
def phone(settings: Settings, ollama: FakeOllama) -> Iterator[TestClient]:
    set_password(settings)
    remote = settings.model_copy(update={"remote_name": PHONE})
    with open_client(remote, ollama, f"https://{PHONE}") as client:
        client.headers["user-agent"] = PHONE_BROWSER
        yield client


# --- The password ---------------------------------------------------------------------


def test_the_password_is_not_saved_itself(settings):
    first, second = hash_password(PASSWORD, QUICK), hash_password(PASSWORD, QUICK)
    assert first != second, "The same password must not look the same twice"
    assert password_matches(PASSWORD, first) and password_matches(PASSWORD, second)
    assert not password_matches(PASSWORD.upper(), first)
    set_password(settings)
    assert PASSWORD.encode() not in settings.database.read_bytes()


def test_the_usual_strength_is_the_recommended_one():
    assert hash_password("x").startswith("scrypt$65536$8$2$")


def test_everything_is_locked_until_you_sign_in(locked):
    for route in locked.app.routes:
        if not isinstance(route, APIRoute) or route.path in ("/health", "/api/login"):
            continue
        for method in route.methods:
            path = route.path.replace("{conversation_id}", "x").replace("{", "").replace("}", "")
            response = locked.request(method, path)
            assert response.status_code == 401 and code(response) == "login_needed", path
    for path in ("/docs", "/redoc", "/openapi.json", "/api/not-invented-yet"):
        assert locked.get(path).status_code == 401, path


def test_the_page_itself_and_the_simple_health_check_stay_open(locked):
    for path in ("/", "/js/app.js", "/manifest.webmanifest", "/icons/icon-192.png", "/health"):
        assert locked.get(path).status_code == 200, path


def test_signing_in(locked, settings):
    response = sign_in(locked)
    assert response.status_code == 204 and response.content == b""
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Path=/" in cookie
    assert "Secure" not in cookie  # This computer itself uses no encryption.
    assert locked.get("/api/conversations").status_code == 200
    assert locked.post("/api/chat", json={"message": "Hello"}).status_code == 200
    key = locked.cookies["jarvis_key"]
    assert len(key) > 40 and key.encode() not in settings.database.read_bytes()


def test_a_wrong_key_or_password_does_not_work(locked):
    response = sign_in(locked, "four random simple word")
    assert response.status_code == 401 and code(response) == "wrong_password"
    assert "set-cookie" not in response.headers
    for value in ("nonsense", "", '"', "a=b; jarvis_key=", "ü"):
        headers = [(b"cookie", b"jarvis_key=" + value.encode())]
        assert locked.get("/api/memories", headers=headers).status_code == 401
    assert locked.post("/api/login", json={"password": "x" * 201}).status_code == 422


def test_a_new_password_signs_out_every_device(locked, settings):
    sign_in(locked)
    set_password(settings, "another set of simple words")
    assert locked.get("/api/memories").status_code == 401
    assert sign_in(locked).status_code == 401
    assert sign_in(locked, "another set of simple words").status_code == 204


def test_without_a_password_only_this_computer_has_access(client, settings, ollama):
    assert client.get("/api/memories").status_code == 200
    assert client.get("/api/devices").json() == {"password_set": False, "devices": []}
    assert code(sign_in(client)) == "password_needed"
    # Tailscale and other programs that pass requests on add these.
    for header in ("X-Forwarded-For", "X-Forwarded-Host", "Forwarded", "Tailscale-User-Login"):
        response = client.get("/api/memories", headers={header: "x"})
        assert response.status_code == 403 and code(response) == "password_needed"
    for changes in ({"remote_name": PHONE}, {"host": "0.0.0.0"}):
        with open_client(settings.model_copy(update=changes), ollama) as reachable:
            assert code(reachable.get("/api/memories")) == "password_needed"


# --- Guessing the password ---------------------------------------------------------------


class Time:
    def __init__(self) -> None:
        self.seconds = 1000.0
        self.day = datetime(2026, 12, 25, 9, 0, tzinfo=UTC)

    def access(self, settings: Settings) -> Access:
        store = AccessStore(Database(settings.database))
        return Access(settings, store, lambda: self.day, lambda: self.seconds)


async def test_guess(access: Access, password: str = "wrong") -> type | None:
    try:
        await access.sign_in(password, "Test")
    except (WrongPassword, TooManyAttempts) as error:
        return type(error)
    return None


test_guess.__test__ = False  # A helper, not a test.


def test_guessing_gets_slower_and_slower(settings):
    set_password(settings)
    time = Time()

    async def guess_for_a_day() -> int:
        access = time.access(settings)
        for _ in range(5):
            assert await test_guess(access) is WrongPassword
        assert await test_guess(access) is TooManyAttempts
        assert await test_guess(access, PASSWORD) is TooManyAttempts, "The right one waits as well"
        time.seconds += 29
        assert await test_guess(access) is TooManyAttempts
        time.seconds += 1
        assert await test_guess(access) is WrongPassword
        time.seconds += 31
        assert await test_guess(access) is TooManyAttempts, "The second wait is longer"
        guesses, end = 0, time.seconds + 24 * 3600
        while time.seconds < end:
            guesses += await test_guess(access) is WrongPassword
            time.seconds += 30
        time.seconds += 900
        assert await test_guess(access, PASSWORD) is None
        assert await test_guess(access) is WrongPassword, (
            "After the right one, counting starts anew"
        )
        assert await test_guess(access, PASSWORD) is None
        return guesses

    assert 90 < asyncio.run(guess_for_a_day()) < 110


def test_many_guesses_at_once_are_counted_one_by_one(settings):
    set_password(settings)

    async def guess_together() -> list:
        access = Time().access(settings)
        return await asyncio.gather(*(test_guess(access) for _ in range(40)))

    results = asyncio.run(guess_together())
    assert results.count(WrongPassword) == 5 and results.count(TooManyAttempts) == 35


def test_a_device_that_is_signed_in_still_works_while_others_have_to_wait(locked):
    sign_in(locked)
    for _ in range(5):
        sign_in(locked, "wrong")
    response = sign_in(locked)
    assert response.status_code == 429 and "seconds" in response.json()["error"]["message"]
    assert locked.get("/api/memories").status_code == 200


# --- Devices --------------------------------------------------------------------------------


def test_a_phone_signs_in_and_is_signed_out_from_the_computer(settings, ollama, phone):
    assert phone.get("/api/memories").status_code == 401
    cookie = sign_in(phone).headers["set-cookie"]
    assert "Secure" in cookie, "Never over a connection without encryption"
    assert phone.get("/api/memories").status_code == 200
    computer = TestClient(phone.app, base_url=BASE_URL, headers={"user-agent": "Edg/143 Windows"})
    sign_in(computer)
    listed = computer.get("/api/devices").json()
    assert listed["password_set"] is True
    assert [(d["name"], d["current"]) for d in listed["devices"]] == [
        ("Edge on Windows", True),
        ("Chrome on Android", False),
    ]
    lost = listed["devices"][1]["id"]
    assert computer.delete(f"/api/devices/{lost}").status_code == 204
    assert phone.get("/api/memories").status_code == 401
    assert computer.get("/api/memories").status_code == 200
    assert code(computer.delete(f"/api/devices/{lost}")) == "device_not_found"


def test_a_device_is_signed_out_after_a_month_without_use(settings):
    set_password(settings)
    time = Time()
    access = time.access(settings)
    key = asyncio.run(access.sign_in(PASSWORD, "Phone"))
    for _ in range(3):  # Each use starts the month again.
        time.day += timedelta(days=29)
        assert access.device_with(key)
    time.day += timedelta(days=31)
    assert access.devices() == []
    assert access.device_with(key) is None


@pytest.mark.parametrize(
    ("browser", "name"),
    [
        (PHONE_BROWSER, "Chrome on Android"),
        ("Mozilla/5.0 (iPhone; CPU iPhone OS 19_0 like Mac OS X) Version/19 Safari/604", "Safari on iPhone"),
        ("Mozilla/5.0 (iPhone) CriOS/143 Safari/604", "Chrome on iPhone"),
        ("Mozilla/5.0 (Windows NT 10.0) Chrome/143 Safari/537 Edg/143", "Edge on Windows"),
        ("python-httpx2/2.18.1", "The terminal chat"),
        ("", "Unknown browser"),
        ("<script>alert(1)</script>", "Unknown browser"),
    ],
)  # fmt: skip
def test_devices_have_names_you_recognise(browser, name):
    assert name_device(browser) == name


# --- Other websites and other names -------------------------------------------------------------


@pytest.mark.parametrize(
    "headers",
    [
        {"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.example"},
        {"Sec-Fetch-Site": "same-site", "Origin": "http://127.0.0.1:3000"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "same-site"},
        {"Origin": "https://evil.example"},
        {"Origin": "http://127.0.0.1:3000"},
        {"Origin": "null"},
    ],
)
def test_other_websites_cannot_do_anything(client, headers):
    for method, path in [
        ("POST", "/api/speech/prepare"),
        ("POST", "/api/memories"),
        ("DELETE", "/api/memories/1"),
        ("POST", "/api/login"),
        ("GET", "/api/conversations"),
    ]:
        response = client.request(method, path, headers=headers)
        assert response.status_code == 403 and code(response) == "foreign_page", path


def test_the_page_itself_can(client):
    for headers in (
        {"Sec-Fetch-Site": "same-origin", "Origin": "http://127.0.0.1:8000"},
        {"Origin": "http://127.0.0.1:8000"},
        {"Sec-Fetch-Site": "none"},
        {},
    ):
        response = client.post("/api/memories", json={"text": "I like tea"}, headers=headers)
        assert response.status_code == 201


@pytest.mark.parametrize(
    "host",
    ["evil.example", "127.0.0.1.evil.example", "localhost.evil.example", "evil@localhost", "", " ",
     "127.0.0.1:1@evil.example", "localhost.", "[::1", "localhost:8000:1", "127.0.0.1/x", "0", "lοcalhost"],
)  # fmt: skip
def test_unknown_names_are_refused(client, host):
    for path in ("/", "/api/memories", "/health"):
        response = client.get(path, headers=[(b"host", host.encode())])
        assert response.status_code == 400 and code(response) == "unknown_address"


@pytest.mark.parametrize("host", ["localhost", "LOCALHOST:8000", "127.0.0.1", "[::1]:8000"])
def test_this_computer_is_known_by_its_usual_names(client, host):
    assert client.get("/api/memories", headers={"host": host}).status_code == 200


# --- Odd and oversized input ----------------------------------------------------------------------


BIG = 99999999999999999999
JSON = {"Content-Type": "application/json"}


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/api/chat", '{"message": "hi", "document_ids": [%d]}' % BIG),
        ("POST", "/api/chat", '{"message": "hi", "document_ids": [0]}'),
        ("POST", "/api/chat", '{"message": "\\u0000 \\u0007"}'),
        ("POST", "/api/chat", '{"message": "hi", "conversation_id": "%s"}' % ("x" * 65)),
        ("DELETE", f"/api/documents/{BIG}", ""),
        ("DELETE", f"/api/memories/{BIG}", ""),
        ("DELETE", f"/api/devices/{BIG}", ""),
        ("POST", f"/api/actions/{BIG}/discard", ""),
        ("GET", f"/api/conversations/{'x' * 65}", ""),
    ],
)
def test_impossible_values_are_explained(client, method, path, body):
    response = client.request(method, path, content=body, headers=JSON)
    assert response.status_code == 422 and code(response) == "invalid_input"


def test_half_an_emoji_and_invisible_characters_are_cleaned(client, ollama):
    response = client.post(
        "/api/chat", content='{"message": "Hi \\ud83d\\u0000 there"}', headers=JSON
    )
    assert response.status_code == 200
    saved = client.get(f"/api/conversations/{response.json()['conversation_id']}").json()
    assert saved["messages"][0]["content"] == "Hi � there"
    fact = client.post("/api/memories", content='{"text": "a\\u0000b \\ude00 😀"}', headers=JSON)
    assert fact.json()["text"] == "ab � 😀"
    assert client.get("/api/conversations", params={"search": "\x00"}).status_code == 200


def test_a_request_can_only_be_so_long(client):
    text = '{"text": "' + "a" * 1_000_000 + '"}'
    response = client.post("/api/memories", content=text, headers=JSON)
    assert response.status_code == 413 and code(response) == "request_too_large"
    # Without saying in advance how long it is.
    pieces = (text[i : i + 65_536].encode() for i in range(0, len(text), 65_536))
    assert client.post("/api/memories", content=pieces, headers=JSON).status_code == 413
    assert client.get("/api/memories").json() == []


def test_browsers_are_told_to_be_strict(client):
    page, data = client.get("/").headers, client.get("/api/memories").headers
    for headers in (page, data, client.get("/", headers={"host": "evil.example"}).headers):
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["cross-origin-resource-policy"] == "same-origin"
        assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert data["cache-control"] == "no-store", "Your data must not stay in the browser's cache"


# --- Settings, start and log --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("given", "name"),
    [("https://Laptop.Tail1234.ts.net/", PHONE), (f" {PHONE}. ", PHONE), ("", ""), ("192.168.1.5", "192.168.1.5")],
)  # fmt: skip
def test_the_remote_name_can_be_the_whole_address(given, name):
    assert Settings(_env_file=None, remote_name=given).remote_name == name


@pytest.mark.parametrize(
    "wrong", ["*", "http://x.example", "x.example/path", "x.example:8000", "laptop", "a b.c"]
)
def test_a_wrong_remote_name_is_refused(wrong):
    with pytest.raises(ValidationError, match="must be a name such as"):
        Settings(_env_file=None, remote_name=wrong)


class PretendServer:
    """Instead of uvicorn, which would wait for requests."""

    started = 0

    def __init__(self, config) -> None:
        self.config = config
        self.should_exit = False

    def run(self) -> None:
        PretendServer.started += 1


@pytest.fixture
def pretend_start(monkeypatch, settings):
    PretendServer.started = 0
    monkeypatch.setattr(start.uvicorn, "Server", PretendServer)
    monkeypatch.setattr(start.threading.Thread, "start", lambda self: None)
    monkeypatch.setattr(start, "set_up_logs", lambda settings: None)

    def run(**changes) -> int:
        monkeypatch.setattr(start, "Settings", lambda: settings.model_copy(update=changes))
        start.main()
        return PretendServer.started

    return run


@pytest.mark.parametrize(
    "changes", [{"host": "0.0.0.0"}, {"host": "192.168.1.5"}, {"remote_name": PHONE}]
)
def test_jarvis_does_not_start_for_others_without_a_password(pretend_start, settings, changes):
    with pytest.raises(SystemExit):
        pretend_start(**changes)
    assert PretendServer.started == 0
    set_password(settings)
    assert pretend_start(**changes) == 1


def test_jarvis_starts_for_this_computer_without_a_password(pretend_start):
    assert pretend_start() == 1


def test_a_file_stops_a_server_without_a_window(settings, monkeypatch):
    settings.stop_file.touch()  # From an earlier time. It must not stop the new server.
    naps = []

    def nap(seconds: float) -> None:
        naps.append(seconds)
        if len(naps) == 3:
            settings.stop_file.touch()

    monkeypatch.setattr(start.time, "sleep", nap)
    server = PretendServer(None)
    start._stop_on_request(server, settings)
    assert server.should_exit and len(naps) == 3 and not settings.stop_file.exists()


@pytest.fixture
def log(settings) -> Iterator:
    root = logging.getLogger()
    before = root.handlers[:], root.level
    settings.log_file.parent.parent.mkdir(exist_ok=True)
    set_up_logs(settings)
    yield settings.log_file
    for handler in root.handlers[:]:
        handler.close()
    root.handlers[:], root.level = before[0], before[1]


def test_an_error_can_be_found_in_the_log_but_your_words_cannot(settings, ollama, log, monkeypatch):
    def fail(*_):
        raise ValueError("cannot handle 'my secret diary'")

    with open_client(settings, ollama) as client:
        monkeypatch.setattr(client.app.state.memory, "remember", fail)
        response = client.post("/api/memories", json={"text": "my secret diary"})
    error = response.json()["error"]
    assert response.status_code == 500 and error["code"] == "internal_error"
    number = error["hint"].split()[-1].rstrip(".")
    written = log.read_text(encoding="utf-8")
    assert f"Error {number}: ValueError" in written
    assert "secret diary" not in written and "secret diary" not in response.text


def test_the_log_says_who_tried_to_get_in(settings, ollama, log):
    set_password(settings)
    with open_client(settings, ollama) as client:
        sign_in(client, "my wrong password")
        sign_in(client)
        client.get("/api/conversations?search=dentist", headers={"Origin": "https://evil.example"})
        client.get("/api/x%0AERROR%20forged", headers={"host": "evil.example"})
    written = log.read_text(encoding="utf-8")
    assert "A wrong password was entered (1 in a row)" in written and "Signed in:" in written
    assert "Refused GET /api/x?ERROR forged: unknown_address" in written
    for private in ("my wrong password", PASSWORD, "dentist", client.cookies["jarvis_key"]):
        assert private not in written


def test_a_full_disk_message_stays_but_a_quote_does_not():
    formatter = PrivateFormatter()
    try:
        try:
            {}["my diary"]
        except KeyError as error:
            raise sqlite3.OperationalError("database or disk is full") from error
    except sqlite3.OperationalError:
        text = formatter.formatException(sys.exc_info())
    assert "database or disk is full" in text and "This led to:" in text
    assert "KeyError" in text and "'my diary'" not in text.split("KeyError")[1]


def test_the_log_does_not_grow_forever(settings, log):
    [file] = [h for h in logging.getLogger().handlers if hasattr(h, "maxBytes")]
    assert file.maxBytes == 1_000_000 and file.backupCount == 3
