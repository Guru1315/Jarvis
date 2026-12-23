"""The microphone: a recording goes in, text comes out."""

from fastapi import APIRouter, Request, status

from backend.api.dependencies import BackgroundDep, SpeechDep
from backend.errors import RecordingTooLarge
from backend.models.schemas import ErrorResponse, SpeechText
from backend.services.speech import MAX_RECORDING_BYTES, MAX_SECONDS

router = APIRouter(prefix="/api/speech", tags=["speech"])

_NOT_INSTALLED = {503: {"model": ErrorResponse, "description": "The speech model is missing"}}


@router.post("/prepare", status_code=status.HTTP_204_NO_CONTENT, responses=_NOT_INSTALLED)
async def prepare(speech: SpeechDep, background: BackgroundDep) -> None:
    """Load the speech model. The page calls this when you start to speak."""
    # A message is on its way, and the processor is needed for it.
    await background.step_aside(MAX_SECONDS)
    await speech.prepare()


@router.post(
    "",
    responses=_NOT_INSTALLED
    | {
        413: {"model": ErrorResponse, "description": "The recording is too large"},
        422: {"model": ErrorResponse, "description": "This is not a usable recording"},
    },
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"audio/wav": {"schema": {"type": "string", "format": "binary"}}},
        }
    },
)
async def transcribe(request: Request, speech: SpeechDep) -> SpeechText:
    """Turn a recording into text: 16-bit WAV, one channel, at most two minutes.

    The recording is not saved. `text` is empty if nobody spoke.
    """
    recording = bytearray()
    async for chunk in request.stream():
        recording += chunk
        if len(recording) > MAX_RECORDING_BYTES:
            raise RecordingTooLarge("The recording is too large.", "Speak for at most two minutes.")
    return SpeechText(text=await speech.transcribe(bytes(recording)))
