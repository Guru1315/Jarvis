"""Tell the browser how strictly to treat the JARVIS page."""

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# The page may only load and contact JARVIS itself. Even if a reply ever managed to
# smuggle code into the page, the browser would refuse to run it or to send data away.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; img-src 'self' data:; object-src 'none'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
# FastAPI's own documentation page loads its scripts from a public server. They may talk to
# JARVIS, because that is what the page is for, but to nobody else.
DOCUMENTATION_PATHS = ("/docs", "/redoc")
DOCUMENTATION_POLICY = (
    "default-src 'none'; script-src https://cdn.jsdelivr.net 'unsafe-inline'; "
    "style-src https://cdn.jsdelivr.net 'unsafe-inline'; worker-src blob:; connect-src 'self'; "
    "img-src 'self' data: https://fastapi.tiangolo.com; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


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
                headers["Permissions-Policy"] = "microphone=(self), camera=(), geolocation=()"
                # Other websites cannot include anything from JARVIS, or keep a hold on its window.
                headers["Cross-Origin-Resource-Policy"] = "same-origin"
                headers["Cross-Origin-Opener-Policy"] = "same-origin"
                if scope["path"].startswith("/api/"):
                    headers["Cache-Control"] = "no-store"  # Your data stays out of the cache.
                else:
                    # Check for a newer file each time, so an update shows up immediately.
                    headers.setdefault("Cache-Control", "no-cache")
                documentation = scope["path"].startswith(DOCUMENTATION_PATHS)
                headers["Content-Security-Policy"] = (
                    DOCUMENTATION_POLICY if documentation else CONTENT_SECURITY_POLICY
                )
            await send(message)

        await self._app(scope, receive, send_with_headers)
