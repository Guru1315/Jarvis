"""Give every error the same JSON shape: {"error": {"code", "message", "hint"}}."""

import logging
import secrets

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from backend.errors import JarvisError

logger = logging.getLogger(__name__)


def _response(
    status_code: int, code: str, message: str, hint: str | None = None, **kwargs
) -> JSONResponse:
    content = {"error": {"code": code, "message": message, "hint": hint}}
    return JSONResponse(content, status_code=status_code, **kwargs)


def error_response(error: JarvisError) -> JSONResponse:
    return JSONResponse({"error": error.to_dict()}, status_code=error.status_code)


async def _jarvis_error(_: Request, error: JarvisError) -> JSONResponse:
    return error_response(error)


async def _invalid_input(_: Request, error: RequestValidationError) -> JSONResponse:
    # Say what is wrong and where, but do not echo back what the user typed.
    problems = []
    for item in error.errors():
        place = ".".join(str(part) for part in item["loc"] if part != "body")
        problems.append(f"{place}: {item['msg']}" if place else item["msg"])
    return _response(422, "invalid_input", "; ".join(problems), "See /docs for the correct format.")


async def _http_error(_: Request, error: HTTPException) -> JSONResponse:
    return _response(
        error.status_code, f"http_{error.status_code}", str(error.detail), headers=error.headers
    )


async def _unexpected_error(request: Request, error: Exception) -> JSONResponse:
    # Uvicorn logs the details right after this. The caller only learns where to find them.
    number = secrets.token_hex(3)
    logger.error("Error %s: %s", number, type(error).__name__)
    log_file = request.app.state.settings.log_file
    return _response(
        500,
        "internal_error",
        "Something went wrong inside JARVIS.",
        f"The log {log_file.parent.name}/{log_file.name} has the details. Look for error {number}.",
    )


def add_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(JarvisError, _jarvis_error)
    app.add_exception_handler(RequestValidationError, _invalid_input)
    app.add_exception_handler(HTTPException, _http_error)
    app.add_exception_handler(Exception, _unexpected_error)
