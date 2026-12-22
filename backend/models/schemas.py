"""The shape of the JSON that goes in and out of the API."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from backend.models.memory import Memory


class ChatRequest(BaseModel):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = Field(
        description="What you want to say to JARVIS.",
        examples=["Hello JARVIS! My name is Asha."],
    )
    conversation_id: str | None = Field(
        default=None,
        description="Send the id from an earlier reply to continue that conversation. "
        "Leave it out to start a new one.",
        examples=[None],
    )
    think: bool = Field(
        default=False,
        description="Let the model reason before it answers. Better for hard questions, "
        "but much slower on a CPU.",
    )


class ReplyStats(BaseModel):
    seconds: float = Field(description="Total time for this reply.")
    first_token_seconds: float = Field(description="Wait before the first word of the answer.")
    reply_tokens: int = Field(description="Tokens the model wrote, including any reasoning.")
    history_messages: int = Field(description="Earlier messages the model could see.")


class ChatResponse(BaseModel):
    conversation_id: str
    reply: str
    thinking: str = Field(description="The model's reasoning. Empty unless think was true.")
    truncated: bool = Field(description="True if the reply stopped at the length limit.")
    saved_memory: Memory | None = Field(
        description='The fact that was saved, if the message was "Remember that ...".'
    )
    stats: ReplyStats


class MessageOut(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime
    stopped: bool = Field(description="True for a reply that was stopped before it was finished.")


class ConversationSummary(BaseModel):
    id: str
    title: str = Field(description="The first message, shortened.")
    updated_at: datetime


class ConversationOut(ConversationSummary):
    created_at: datetime
    messages: list[MessageOut]
    notes: str = Field(description="JARVIS's own notes on the oldest messages. Often empty.")
    context_start: int = Field(
        description="The number of old messages the model no longer sees in full."
    )


class AppHealth(BaseModel):
    status: Literal["ok"]
    service: str
    version: str
    uptime_seconds: float


class OllamaHealth(BaseModel):
    status: Literal["ok", "model_not_installed", "unavailable"]
    ollama_url: str
    ollama_version: str | None = None
    model: str
    model_installed: bool = False
    model_loaded: bool = Field(
        default=False,
        description="True if the model is already in memory, so the next reply starts fast.",
    )
    message: str
    hint: str | None = None


class ErrorDetail(BaseModel):
    code: str = Field(examples=["ollama_unavailable"])
    message: str = Field(examples=["JARVIS cannot reach Ollama at http://127.0.0.1:11434."])
    hint: str | None = Field(default=None, examples=["Start the Ollama app, or run: ollama serve"])


class ErrorResponse(BaseModel):
    """Every error from JARVIS has this shape."""

    error: ErrorDetail


class SpeechText(BaseModel):
    text: str = Field(description="What was said. Empty if nobody spoke.")
