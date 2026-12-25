"""List, read back or delete conversations."""

from typing import Annotated

from fastapi import APIRouter, Query, status

from backend.api.dependencies import StoreDep
from backend.models.schemas import ConversationOut, ConversationSummary, ErrorResponse
from backend.models.text import CleanText, ConversationId

router = APIRouter(
    prefix="/api/conversations",
    tags=["conversations"],
    responses={404: {"model": ErrorResponse}},
)


@router.get("")
async def list_conversations(
    store: StoreDep,
    search: Annotated[
        CleanText, Query(max_length=200, description="Only conversations that contain all these words.")
    ] = "",
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
) -> list[ConversationSummary]:
    """Your conversations, the most recently used first."""
    return [
        ConversationSummary.model_validate(item, from_attributes=True)
        for item in store.list_recent(search, limit)
    ]


@router.get("/{conversation_id}")
async def get_conversation(conversation_id: ConversationId, store: StoreDep) -> ConversationOut:
    return ConversationOut.model_validate(store.get(conversation_id), from_attributes=True)


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(conversation_id: ConversationId, store: StoreDep) -> None:
    store.delete(conversation_id)
