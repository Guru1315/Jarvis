"""What JARVIS remembers about you: facts and preferences."""

from fastapi import APIRouter, status

from backend.api.dependencies import MemoryDep
from backend.models.memory import Memory, NewMemory, Preferences
from backend.models.schemas import ErrorResponse
from backend.models.text import RowId

router = APIRouter(prefix="/api", tags=["memory"])


@router.get("/memories")
async def list_memories(memory: MemoryDep) -> list[Memory]:
    """The facts you asked JARVIS to remember, the oldest first."""
    return memory.facts()


@router.post(
    "/memories",
    status_code=status.HTTP_201_CREATED,
    responses={409: {"model": ErrorResponse, "description": "The memory is full"}},
)
async def add_memory(new: NewMemory, memory: MemoryDep) -> Memory:
    """Remember a fact in every conversation. A fact that is already known is not added twice."""
    return memory.remember(new.text)[0]


@router.delete(
    "/memories/{memory_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"model": ErrorResponse}},
)
async def delete_memory(memory_id: RowId, memory: MemoryDep) -> None:
    memory.forget(memory_id)


@router.get("/preferences")
async def get_preferences(memory: MemoryDep) -> Preferences:
    return memory.preferences


@router.put("/preferences")
async def save_preferences(preferences: Preferences, memory: MemoryDep) -> Preferences:
    memory.save_preferences(preferences)
    return preferences
