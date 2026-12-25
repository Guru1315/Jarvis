"""Sign in, and see or sign out the devices that are signed in."""

from datetime import datetime, timedelta

from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel, Field

from backend.api.dependencies import AccessDep
from backend.api.guard import KEY_COOKIE, LOGIN_PATH, host_name, key_of
from backend.config.settings import LOOPBACK_NAMES
from backend.models.schemas import ErrorResponse
from backend.models.text import RowId
from backend.services.access import MAX_PASSWORD_CHARS, name_device

router = APIRouter(prefix="/api", tags=["access"])

# The longest that browsers allow. JARVIS itself signs a device out after 30 days without use.
_KEEP_COOKIE = timedelta(days=400)


class Login(BaseModel):
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_CHARS)


class DeviceOut(BaseModel):
    id: int
    name: str = Field(
        description="What the browser says about itself.", examples=["Edge on Windows"]
    )
    signed_in_at: datetime
    last_used_at: datetime = Field(description="Accurate to the hour.")
    current: bool = Field(description="True for the device that asks.")


class DevicesOut(BaseModel):
    password_set: bool = Field(description="Without a password, only this computer has access.")
    devices: list[DeviceOut]


@router.post(
    LOGIN_PATH.removeprefix("/api"),
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        401: {"model": ErrorResponse, "description": "Not the password"},
        429: {"model": ErrorResponse, "description": "Too many wrong passwords in a row"},
    },
)
async def sign_in(login: Login, request: Request, response: Response, access: AccessDep) -> None:
    """Sign this device in. It gets a key as a cookie, and sends it with every request."""
    name = name_device(request.headers.get("user-agent", ""))
    key = await access.sign_in(login.password, name)
    response.set_cookie(
        KEY_COOKIE,
        key,
        max_age=int(_KEEP_COOKIE.total_seconds()),
        httponly=True,  # Scripts cannot read it.
        samesite="strict",  # Other websites cannot use it.
        # Only over an encrypted connection. This computer itself does not need one.
        secure=host_name(request.headers) not in LOOPBACK_NAMES,
    )


@router.get("/devices")
async def list_devices(request: Request, access: AccessDep) -> DevicesOut:
    """The devices that are signed in, the last one used first."""
    this = access.device_with(key_of(request.headers))
    return DevicesOut(
        password_set=access.password_set,
        devices=[
            DeviceOut(
                id=device.id,
                name=device.name,
                signed_in_at=device.signed_in_at,
                last_used_at=device.last_used_at,
                current=this is not None and device.id == this.id,
            )
            for device in access.devices()
        ],
    )


@router.delete(
    "/devices/{device_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"model": ErrorResponse}},
)
async def sign_out(device_id: RowId, access: AccessDep) -> None:
    """Sign a device out, for example a phone that you lost."""
    access.sign_out(device_id)
