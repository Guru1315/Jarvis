"""Chat endpoints: the whole reply at once, or word by word as it is written."""

import json
import logging
from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import Any

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from fastapi.sse import format_sse_event

from backend.api.dependencies import ChatServiceDep
from backend.errors import JarvisError
from backend.models.schemas import ChatRequest, ChatResponse, ErrorResponse
from backend.services.chat_service import ChatService, Turn

logger = logging.getLogger(__name__)
router = APIRouter(
    prefix="/api/chat",
    tags=["chat"],
    responses={code: {"model": ErrorResponse} for code in (404, 409, 422, 502, 503, 504)},
)


@router.post("")
async def chat(request: ChatRequest, service: ChatServiceDep) -> ChatResponse:
    """Send a message and wait for the complete reply."""
    return await service.reply_in_full(await service.prepare(request))


@router.post(
    "/stream",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}, "description": "The reply as events"}},
)
async def chat_stream(request: ChatRequest, service: ChatServiceDep) -> StreamingResponse:
    """Send a message and receive the reply as it is written (Server-Sent Events).

    Events arrive in this order: `start`, `memory` if a fact was saved, `progress` while JARVIS
    reads a long document for a summary, any `thinking`, `token` many times, `done`. If you asked
    for an action, such as an email, there is `drafting` instead of `token`, and `done` has the
    drafts under `actions`.
    If something fails part-way, the last event is `error` instead of `done`.
    """
    turn = await service.prepare(request)
    return StreamingResponse(
        _events(service, turn),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _events(service: ChatService, turn: Turn) -> AsyncIterator[bytes]:
    yield _event("start", {"conversation_id": turn.conversation_id})
    try:
        async with aclosing(service.reply(turn)) as parts:
            async for part in parts:
                if part.response:
                    yield _event("done", part.response.model_dump(mode="json"))
                elif part.memory:
                    yield _event("memory", part.memory.model_dump(mode="json"))
                else:
                    yield _event(part.kind, {"text": part.text})
    except JarvisError as error:
        yield _event("error", error.to_dict())
    except Exception:
        logger.exception("Unexpected error while streaming a reply")
        yield _event("error", JarvisError("Something went wrong inside JARVIS.").to_dict())


def _event(name: str, data: dict[str, Any]) -> bytes:
    return format_sse_event(event=name, data_str=json.dumps(data, ensure_ascii=False))
