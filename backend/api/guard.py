"""Stands in front of JARVIS and decides which requests may come in.

Everything that shows or changes your data needs a signed-in device as soon as there is a
password. A new address under /api is locked by default: nobody has to remember to lock it.
"""

import logging
import re
from http.cookies import CookieError, SimpleCookie
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from backend.api.error_handlers import error_response
from backend.config.settings import LOOPBACK_NAMES, Settings
from backend.errors import (
    ForeignPage,
    JarvisError,
    RequestTooLarge,
    UnknownAddress,
)

logger = logging.getLogger(__name__)

KEY_COOKIE = "jarvis_key"
LOGIN_PATH = "/api/login"
LOCKED_PATHS = ("/api/", "/health/", "/docs", "/redoc", "/openapi.json")
# These accept files and have their own limits.
UPLOAD_PATHS = ("/api/documents", "/api/speech")
MOST_BYTES = 1_000_000
_HOST = re.compile(r"(\[::1\]|[\w.-]+)(?::\d{1,5})?", re.ASCII)
_READING = ("GET", "HEAD", "OPTIONS")
# A program that passes requests on, such as Tailscale, adds these.
_PASSED_ON = ("x-forwarded-for", "x-forwarded-host", "forwarded", "tailscale-user-login")


class Guard:
    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self._app = app
        self._names = settings.names

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self._app(scope, receive, send)
            return
        if scope["type"] != "http":
            return  # JARVIS uses nothing else.
        headers = Headers(scope=scope)
        try:
            self._check(scope, headers)
        except JarvisError as error:
            # A page that waits for the password asks again and again. That is nothing special.
            level = logging.DEBUG if error.code == "login_needed" else logging.WARNING
            logger.log(
                level, "Refused %s %s: %s", scope["method"], _safe(scope["path"]), error.code
            )
            await error_response(error)(scope, receive, send)
            return
        if scope["path"] not in UPLOAD_PATHS:
            receive = _limited(receive)
        await self._app(scope, receive, send)

    def _check(self, scope: Scope, headers: Headers) -> None:
        name = host_name(headers)
        path = scope["path"]
        if name not in self._names:
            # Otherwise a malicious website could point its own domain at this computer.
            raise UnknownAddress(
                "JARVIS does not answer under this address.",
                "If it is your own, write it into .env as JARVIS_REMOTE_NAME.",
            )
        locked = path.startswith(LOCKED_PATHS)
        if (locked or scope["method"] not in _READING) and _from_another_page(headers):
            raise ForeignPage("Only the JARVIS page itself can do this.")
        if locked and path != LOGIN_PATH:
            from_outside = name not in LOOPBACK_NAMES or any(sign in headers for sign in _PASSED_ON)
            scope["app"].state.access.check(key_of(headers), from_outside)
        length = headers.get("content-length", "")
        if path not in UPLOAD_PATHS and length.isdecimal() and int(length) > MOST_BYTES:
            raise RequestTooLarge("This request is too large.")


def host_name(headers: Headers) -> str:
    """The name in the address bar, without the port."""
    found = _HOST.fullmatch(headers.get("host", ""))
    return found[1].strip("[]").lower() if found else ""


def key_of(headers: Headers) -> str | None:
    try:
        cookie = SimpleCookie(headers.get("cookie", "")).get(KEY_COOKIE)
    except CookieError:
        return None
    return cookie.value if cookie else None


def _from_another_page(headers: Headers) -> bool:
    """Browsers say which page a request comes from. A page cannot fake these two headers."""
    site = headers.get("sec-fetch-site")
    if site:
        return site not in ("same-origin", "none")
    origin = headers.get("origin")  # For older browsers.
    return bool(origin) and urlsplit(origin).netloc != headers.get("host")


def _limited(receive: Receive) -> Receive:
    """For requests that do not say how long they are."""
    received = 0

    async def receive_some() -> Message:
        nonlocal received
        message = await receive()
        received += len(message.get("body", b""))
        if received > MOST_BYTES:
            raise HTTPException(413, "This request is too large.")
        return message

    return receive_some


def _safe(path: str) -> str:
    """A path for the log: short, on one line, and without the numbers of your data."""
    start = "/".join(path.split("/")[:3])[:40]
    return "".join(c if c.isascii() and c.isprintable() else "?" for c in start)
