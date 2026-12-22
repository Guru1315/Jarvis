"""Give every error the same JSON shape: {"error": {"code", "message", "hint"}}."""


from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from backend.errors import JarvisError



def _response(
    status_code: int, code: str, message: str, hint: str | None = None, **kwargs
) -> JSONResponse:
    content = {"error": {"code": code, "message": message, "hint": hint}}
    return JSONResponse(content, status_code=status_code, **kwargs)


async def _jarvis_error(_: Request, error: JarvisError) -> JSONResponse:
    return JSONResponse({"error": error.to_dict()}, status_code=error.status_code)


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


async def _unexpected_error(_: Request, error: Exception) -> JSONResponse:
    # Uvicorn logs the full traceback. The caller only learns that something broke.
    return _response(500, "internal_error", "Something went wrong inside JARVIS.")


def add_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(JarvisError, _jarvis_error)
    app.add_exception_handler(RequestValidationError, _invalid_input)
    app.add_exception_handler(HTTPException, _http_error)
    app.add_exception_handler(Exception, _unexpected_error)
