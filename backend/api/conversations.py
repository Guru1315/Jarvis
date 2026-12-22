"""List, read back or delete conversations."""

from fastapi import APIRouter, status

from backend.api.dependencies import StoreDep
from backend.models.schemas import ConversationOut, ConversationSummary, ErrorResponse

router = APIRouter(
    prefix="/api/conversations",
    tags=["conversations"],
    responses={404: {"model": ErrorResponse}},
)


@router.get("")
async def list_conversations(store: StoreDep) -> list[ConversationSummary]:
    """All conversations, the most recently used first."""
    return [
        ConversationSummary.model_validate(item, from_attributes=True)
        for item in store.list_recent()
    ]


@router.get("/{conversation_id}")
async def get_conversation(conversation_id: str, store: StoreDep) -> ConversationOut:
    return ConversationOut.model_validate(store.get(conversation_id), from_attributes=True)


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(conversation_id: str, store: StoreDep) -> None:
    store.delete(conversation_id)
