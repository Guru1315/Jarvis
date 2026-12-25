"""Checks the real container from outside. GitHub runs this after every push.

    python tests/container_check.py

It needs Docker and nothing else. A pretend Ollama on this computer takes the place of the real
one, so no model is downloaded. It uses its own project name, and removes what it made.
"""

import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.cookiejar import CookieJar
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PASSWORD = "only for this check, nowhere else"
ADDRESS = "http://127.0.0.1:8000"
OLLAMA_PORT = 11999
COMPOSE = ["docker", "compose", "--project-name", "jarvis-check"]
ENVIRONMENT = os.environ | {
    "DOCKER_OLLAMA_URL": f"http://host.docker.internal:{OLLAMA_PORT}",
    "TZ": "Asia/Kolkata",
}


class PretendOllama(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        models = {"models": [{"name": "qwen3:4b"}]}
        self._answer({"version": "0.40.25"} if self.path == "/api/version" else models)

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/api/show":
            self._answer({"thinking": {"values": [True], "default": True}})
        else:
            done = {"done": True, "done_reason": "stop", "prompt_eval_count": 9, "eval_count": 2}
            self._answer({"message": {"content": "Hello from"}, "done": False},
                         {"message": {"content": " the container!"}, **done})  # fmt: skip

    def _answer(self, *lines: dict) -> None:
        data = "\n".join(map(json.dumps, lines)).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_: object) -> None:
        pass


def compose(*arguments: str, text: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [*COMPOSE, *arguments], input=text, capture_output=True, text=True, env=ENVIRONMENT
    )


def inside(command: str) -> str:
    result = compose("exec", "-T", "jarvis", "sh", "-c", command)
    return (result.stdout + result.stderr).strip()


passed: list[str] = []


def check(what: str, right: bool, more: object = "") -> None:
    print("ok  " if right else "FAIL", what, "" if right else more, flush=True)
    if right:
        passed.append(what)
    else:
        print(compose("logs", "--tail", "40").stdout)
        raise SystemExit(1)


class Browser:
    def __init__(self) -> None:
        self._open = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))

    def ask(self, path: str, body: dict | None = None) -> tuple[int, dict]:
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(ADDRESS + path, data, {"Content-Type": "application/json"})
        try:
            with self._open.open(request, timeout=30) as response:
                return response.status, json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())


def wait_until_healthy() -> float:
    started = time.monotonic()
    while time.monotonic() - started < 60:
        state = compose("ps", "jarvis", "--format", "{{.Health}}").stdout.strip()
        if state == "healthy":
            return time.monotonic() - started
        time.sleep(1)
    check("the container becomes healthy", False, state)
    return 0


def main() -> None:
    server = ThreadingHTTPServer(("0.0.0.0", OLLAMA_PORT), PretendOllama)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    refused = compose("run", "--rm", "--no-deps", "jarvis")
    check("it does not start without a password", refused.returncode == 1, refused.stdout)
    check("and says why", "there is no password" in refused.stderr + refused.stdout, refused.stderr)

    set_password = ["run", "--rm", "--no-deps", "-T", "jarvis", "python", "scripts/set_password.py"]
    saved = compose(*set_password, text=PASSWORD + "\n")
    check("a password can be set", saved.returncode == 0, saved.stderr)

    started = compose("up", "--detach", "--no-deps", "jarvis")
    check("it starts", started.returncode == 0, started.stderr)
    print(f"     healthy after {wait_until_healthy():.0f} s")

    browser = Browser()
    check("the page is there", b"JARVIS" in urllib.request.urlopen(ADDRESS).read())
    check("everything else is locked", browser.ask("/api/conversations")[0] == 401)
    check("a wrong password", browser.ask("/api/login", {"password": "x" * 20})[0] == 401)
    check("the right password", browser.ask("/api/login", {"password": PASSWORD})[0] == 204)
    status, health = browser.ask("/health/ollama")
    check("it reaches Ollama", status == 200 and health["status"] == "ok", health)
    status, reply = browser.ask("/api/chat", {"message": "Hello"})
    check("it answers", status == 200 and "the container" in reply["reply"], reply)

    check("it does not run as root", inside("id -u") == "1000", inside("id -u"))
    check(
        "its files cannot be changed", "Read-only" in inside("touch /app/x"), inside("touch /app/x")
    )
    check(
        "only it can open its data", inside("stat -c %a /data") == "700", inside("stat -c %a /data")
    )
    check(
        "nothing private is in the image",
        inside("ls -A /app") == "backend\nfrontend\nrequirements.lock\nscripts",
        inside("ls -A /app"),
    )  # noqa: E501
    check("it knows your time zone", inside("date +%z") == "+0530", inside("date +%z"))
    speech = inside("python -c 'import sherpa_onnx, pypdfium2; print(1)'")
    check("speech and PDF files can work", speech == "1", speech)

    stopping = time.monotonic()
    compose("stop")
    seconds = time.monotonic() - stopping
    check("it stops by itself, without being killed", seconds < 9, f"{seconds:.0f} s")
    compose("start", "jarvis")
    wait_until_healthy()
    status, conversations = browser.ask("/api/conversations")
    check("after a restart, everything is still there", status == 200 and len(conversations) == 1)


if __name__ == "__main__":
    try:
        main()
        print("ALL OK")
        if os.environ.get("GITHUB_ACTIONS"):  # Shown on the page of the run.
            print(f"::notice title=Container::{len(passed)} checks passed: {', '.join(passed)}")
    finally:
        compose("down", "--volumes")
    sys.exit(0)
