"""The shape of the JSON that goes in and out of the API."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from backend.models.action import ActionKind, ActionStatus
from backend.models.memory import Memory
from backend.models.text import CleanText, ConversationId, RowId, SomeText


class ChatRequest(BaseModel):
    message: SomeText = Field(
        description="What you want to say to JARVIS.",
        examples=["Hello JARVIS! My name is Asha."],
    )
    conversation_id: ConversationId | None = Field(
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
    document_ids: list[RowId] | None = Field(
        default=None,
        max_length=20,
        description="Answer from these documents. The conversation remembers them, so leave this "
        "out to keep them, or send an empty list to stop using them.",
        examples=[None],
    )


class ReplyStats(BaseModel):
    seconds: float = Field(description="Total time for this reply.")
    first_token_seconds: float = Field(description="Wait before the first word of the answer.")
    reply_tokens: int = Field(description="Tokens the model wrote, including any reasoning.")
    history_messages: int = Field(description="Earlier messages the model could see.")


class Source(BaseModel):
    """A passage from a document that says the same as the reply, so that you can check it."""

    document_id: int
    document: str
    page: int = Field(description="Counted from the start of the file, so the cover is page 1.")
    text: str


class ActionOut(BaseModel):
    """Something JARVIS prepared. It is carried out only after you approve it."""

    id: int
    kind: ActionKind
    status: ActionStatus
    fields: dict[str, str] = Field(description="What will be sent. A field can still be empty.")
    changed_at: datetime
    problem: str = Field(description="What went wrong, if something did.")


class ActionsOut(BaseModel):
    ready: dict[ActionKind, bool] = Field(description="True for each action that is set up.")
    recent: list[ActionOut] = Field(description="What you approved, the latest first.")


class DraftChanges(BaseModel):
    # Only against floods. The service says how long each field may really be.
    fields: dict[str, Annotated[CleanText, Field(max_length=100_000)]] = Field(
        max_length=20,
        description="Exactly what to send, with your changes.",
        examples=[{"to": "asha@example.com", "subject": "Hello", "text": "Hi Asha"}],
    )


class Approval(DraftChanges):
    again: bool = Field(
        default=False, description="Repeat it although it may have been carried out already."
    )


class ChatResponse(BaseModel):
    conversation_id: str
    reply: str
    thinking: str = Field(description="The model's reasoning. Empty unless think was true.")
    truncated: bool = Field(description="True if the reply stopped at the length limit.")
    saved_memory: Memory | None = Field(
        description='The fact that was saved, if the message was "Remember that ...".'
    )
    sources: list[Source] = Field(description="Where to check this reply in your documents.")
    actions: list[ActionOut] = Field(
        default=[], description="What JARVIS prepared for you to approve. Usually nothing."
    )
    replaced_action: int | None = Field(
        default=None, description="The draft that the new one replaces, if you asked for a change."
    )
    stats: ReplyStats


class MessageOut(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime
    stopped: bool = Field(description="True for a reply that was stopped before it was finished.")
    sources: list[Source] = Field(description="Where to check a reply in your documents.")
    actions: list[ActionOut] = Field(description="What JARVIS prepared for you to approve.")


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
    document_ids: list[int] = Field(description="The documents this conversation is about.")


class DocumentOut(BaseModel):
    id: int
    name: str
    pages: int
    added_at: datetime
    passages: int = Field(description="JARVIS cuts the text into passages of a few sentences.")
    searchable: int = Field(
        description="Passages that can be found by their meaning. The others are being prepared, "
        "and can be found by their words."
    )
    notes_complete: bool = Field(description="True if a summary can start at once.")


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
    search_model: str = Field(description="Finds passages in documents by their meaning.")
    search_model_installed: bool = False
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
