"""Read back or delete a conversation."""

from fastapi import APIRouter, status

from backend.api.dependencies import StoreDep
from backend.models.schemas import ConversationOut, ErrorResponse

router = APIRouter(
    prefix="/api/conversations",
    tags=["conversations"],
    responses={404: {"model": ErrorResponse}},
)


@router.get("/{conversation_id}")
async def get_conversation(conversation_id: str, store: StoreDep) -> ConversationOut:
    return ConversationOut.model_validate(store.get(conversation_id), from_attributes=True)


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(conversation_id: str, store: StoreDep) -> None:
    store.delete(conversation_id)
