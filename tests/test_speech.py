"""Speech: a recording goes in, text comes out. The model itself is replaced by a pretend one."""

import hashlib
import io
import tarfile
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx2
import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.services.speech import (
    MAX_RECORDING_BYTES,
    MAX_SECONDS,
    PIECE_SECONDS,
    cut_at_pauses,
)
from scripts.get_speech_model import DownloadFailed, install
from tests.conftest import BASE_URL


class PretendEar:
    def __init__(self):
        self.text = " Hello   JARVIS\n"
        self.loaded = 0
        self.heard = []
        self.problem = None

    def load(self, folder, threads):
        self.loaded += 1
        if self.problem == "load":
            raise RuntimeError("broken file")
        return self.listen

    def listen(self, rate, samples):
        if self.problem == "listen":
            raise RuntimeError("no idea")
        self.heard.append((rate, samples))
        return self.text


@pytest.fixture
def ear():
    return PretendEar()


@pytest.fixture
def speech_client(settings, ollama, ear):
    settings.speech_model.mkdir()
    (settings.speech_model / "tokens.txt").touch()
    app = create_app(settings, httpx2.MockTransport(ollama.handle), ear.load)
    with TestClient(app, base_url=BASE_URL, raise_server_exceptions=False) as client:
        yield client


def recording(seconds=0.5, rate=16_000, channels=1, width=2):
    file = io.BytesIO()
    with wave.open(file, "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(width)
        wav.setframerate(rate)
        wav.writeframes(b"\x00\x40" * int(seconds * rate) * channels * (width // 2 or 1))
    return file.getvalue()


def hear(client, content):
    return client.post("/api/speech", content=content, headers={"Content-Type": "audio/wav"})


def error_code(response):
    return response.status_code, response.json()["error"]["code"]


def test_a_recording_becomes_text(speech_client, ear):
    response = hear(speech_client, recording(seconds=0.5))
    assert response.status_code == 200
    assert response.json() == {"text": "Hello JARVIS"}
    [(rate, samples)] = ear.heard
    assert rate == 16_000 and len(samples) == 8_000
    assert set(samples) == {0.5}


def test_the_model_is_loaded_once_and_only_when_needed(speech_client, ear):
    assert ear.loaded == 0
    assert speech_client.post("/api/speech/prepare").status_code == 204
    assert ear.loaded == 1
    hear(speech_client, recording())
    hear(speech_client, recording())
    assert ear.loaded == 1


def test_the_model_leaves_the_memory_after_a_while(speech_client, ear):
    speech = speech_client.app.state.speech
    speech._keep_loaded_seconds = 0.05
    hear(speech_client, recording())
    assert speech._listen is not None
    time.sleep(0.3)
    assert speech_client.get("/health").status_code == 200
    assert speech._listen is None
    assert hear(speech_client, recording()).status_code == 200
    assert ear.loaded == 2


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"this is not a recording",
        recording()[:30],
        recording(channels=2),
        recording(width=1),
        recording(rate=4_000),
        recording(seconds=MAX_SECONDS + 1),
    ],
    ids=["empty", "text", "cut off", "stereo", "8 bit", "telephone at night", "too long"],
)
def test_unusable_recordings_are_explained(speech_client, ear, content):
    assert error_code(hear(speech_client, content)) == (422, "invalid_recording")
    assert ear.heard == []


def test_a_cut_off_recording_is_still_used(speech_client, ear):
    assert hear(speech_client, recording(seconds=1)[:-9_001]).status_code == 200
    assert len(ear.heard[0][1]) == 11_499


def test_long_recordings_are_cut_at_pauses(speech_client, ear):
    rate = 1_000
    speech, pause = [0.5] * 9 * rate, [0.0] * rate
    samples = [*speech, *pause] * 7  # 70 seconds, with a pause at the end of every ten
    pieces = list(cut_at_pauses(rate, samples))
    assert [sample for piece in pieces for sample in piece] == samples
    assert len(pieces) > 3
    assert all(len(piece) <= PIECE_SECONDS * rate for piece in pieces)
    assert all(piece[0] == 0 and piece[-1] == 0 for piece in pieces[1:])

    ear.text = "piece"
    text = hear(speech_client, recording(seconds=70)).json()["text"]
    assert text == " ".join(["piece"] * len(ear.heard))
    assert len(ear.heard) > 3


def test_a_huge_upload_is_refused(speech_client, ear):
    content = b"\0" * (MAX_RECORDING_BYTES + 1)
    assert error_code(hear(speech_client, content)) == (413, "recording_too_large")
    assert ear.heard == []


def test_a_missing_model_is_explained(client):
    for path in ("/api/speech/prepare", "/api/speech"):
        response = client.post(path, content=recording())
        assert error_code(response) == (503, "speech_not_installed")
        assert "get_speech_model.py" in response.json()["error"]["hint"]


@pytest.mark.parametrize("problem", ["load", "listen"])
def test_a_broken_model_is_explained(speech_client, ear, problem):
    ear.problem = problem
    assert error_code(hear(speech_client, recording())) == (500, "speech_failed")
    ear.problem = None
    assert hear(speech_client, recording()).status_code == 200


def test_the_server_answers_others_while_it_listens(speech_client, ear):
    free = threading.Event()
    ear.listen = lambda rate, samples: "done" if free.wait(5) else "nobody came"
    answers = []
    listening = threading.Thread(target=lambda: answers.append(hear(speech_client, recording())))
    listening.start()
    assert speech_client.get("/health").status_code == 200
    free.set()
    listening.join()
    assert answers[0].json() == {"text": "done"}


def test_what_was_said_is_not_logged(speech_client, ear, caplog):
    ear.text = "my secret word"
    hear(speech_client, recording())
    assert "Understood 0.5s of speech" in caplog.text
    assert "secret" not in caplog.text


# --- The script that installs the model ---------------------------------------------


@pytest.fixture
def archive(tmp_path):
    source = tmp_path / "source" / "some-model"
    (source / "test_wavs").mkdir(parents=True)
    (source / "tokens.txt").write_text("a 1")
    (source / "test_wavs" / "0.wav").write_text("x")
    path = tmp_path / "model.tar.bz2"
    with tarfile.open(path, "w:bz2") as tar:
        tar.add(source, "some-model")
    return path


def test_install(archive, tmp_path):
    folder = tmp_path / "models" / "speech"
    install(archive.as_uri(), hashlib.sha256(archive.read_bytes()).hexdigest(), folder)
    assert [path.name for path in folder.iterdir()] == ["tokens.txt"]
    assert [path.name for path in folder.parent.iterdir()] == ["speech"]


def test_a_changed_file_is_not_installed(archive, tmp_path):
    folder = tmp_path / "models" / "speech"
    with pytest.raises(DownloadFailed, match="damaged"):
        install(archive.as_uri(), "0" * 64, folder)
    assert list(folder.parent.iterdir()) == []


def test_a_lost_connection_is_continued(archive, tmp_path, monkeypatch):
    monkeypatch.setattr("scripts.get_speech_model.time.sleep", lambda seconds: None)
    content = archive.read_bytes()
    asked = []

    class Unreliable(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.headers["Range"])
            rest = content[int(self.headers["Range"].removeprefix("bytes=").removesuffix("-")) :]
            self.send_response(206)
            self.send_header("Content-Length", str(len(rest)))
            self.end_headers()
            self.wfile.write(rest[:100])  # and then it hangs up

        def log_message(self, *args):
            pass

    with HTTPServer(("127.0.0.1", 0), Unreliable) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        folder = tmp_path / "models" / "speech"
        url = f"http://127.0.0.1:{server.server_port}/model"
        install(url, hashlib.sha256(content).hexdigest(), folder)
        server.shutdown()
    assert (folder / "tokens.txt").is_file()
    assert asked[:2] == ["bytes=0-", "bytes=100-"]


def test_a_failed_download_is_explained(tmp_path, monkeypatch):
    monkeypatch.setattr("scripts.get_speech_model.time.sleep", lambda seconds: None)
    with pytest.raises(DownloadFailed, match="download failed"):
        install((tmp_path / "missing").as_uri(), "", tmp_path / "models" / "speech")
