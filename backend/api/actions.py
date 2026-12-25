"""Approve or discard what JARVIS has prepared. Nothing leaves this computer without approval."""

from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request

from backend.api.dependencies import ActionsDep
from backend.errors import ForeignPage
from backend.models.schemas import ActionOut, ActionsOut, Approval, DraftChanges, ErrorResponse


async def _only_our_own_page(request: Request) -> None:
    """Browsers say which page a request comes from. Another website may never approve anything."""
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.headers.get("host"):
        raise ForeignPage("Only the JARVIS page itself can approve or discard a draft.")


router = APIRouter(
    prefix="/api/actions",
    tags=["actions"],
    dependencies=[Depends(_only_our_own_page)],
    responses={code: {"model": ErrorResponse} for code in (403, 404, 409, 422)},
)


@router.get("")
async def list_actions(actions: ActionsDep) -> ActionsOut:
    """Which actions are set up, and what you approved, the latest first."""
    recent = [ActionOut.model_validate(item, from_attributes=True) for item in actions.recent()]
    return ActionsOut(ready=actions.ready, recent=recent)


@router.post("/{action_id}/approve")
async def approve_action(action_id: int, approval: Approval, actions: ActionsDep) -> ActionOut:
    """Carry out a draft with exactly these fields.

    The answer says what became of it: `done`, `failed`, or `unknown` if the connection broke
    after it was sent.
    """
    action = await actions.approve(action_id, approval.fields, approval.again)
    return ActionOut.model_validate(action, from_attributes=True)


@router.put("/{action_id}")
async def edit_action(action_id: int, changes: DraftChanges, actions: ActionsDep) -> ActionOut:
    """Save your changes to a draft without carrying it out. It may still be incomplete."""
    return ActionOut.model_validate(actions.edit(action_id, changes.fields), from_attributes=True)


@router.post("/{action_id}/discard")
async def discard_action(action_id: int, actions: ActionsDep) -> ActionOut:
    return ActionOut.model_validate(actions.discard(action_id), from_attributes=True)
