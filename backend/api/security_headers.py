"""Tell the browser how strictly to treat the JARVIS page."""

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# The page may only load and contact JARVIS itself. Even if a reply ever managed to
# smuggle code into the page, the browser would refuse to run it or to send data away.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; img-src 'self' data:; object-src 'none'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
# FastAPI's own documentation pages load their scripts from a public server.
DOCUMENTATION_PATHS = ("/docs", "/redoc")


class SecurityHeadersMiddleware:
    """Written at the lowest level on purpose: it does not hold back streamed replies."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "no-referrer"
                # Check for a newer file each time, so an update shows up immediately.
                headers.setdefault("Cache-Control", "no-cache")
                if not scope["path"].startswith(DOCUMENTATION_PATHS):
                    headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
            await send(message)

        await self._app(scope, receive, send_with_headers)
