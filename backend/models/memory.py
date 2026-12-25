"""What JARVIS knows about you in every conversation."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from backend.models.text import clean

MAX_FACT_CHARS = 300


def _on_one_line(text: str) -> str:
    return " ".join(clean(text).split())


class Preferences(BaseModel):
    name: Annotated[str, StringConstraints(max_length=60), AfterValidator(_on_one_line)] = Field(
        default="", description="What JARVIS should call you.", examples=["Asha"]
    )
    reply_length: Literal["short", "normal", "detailed"] = "normal"


class NewMemory(BaseModel):
    text: Annotated[
        str, AfterValidator(_on_one_line), StringConstraints(min_length=1, max_length=MAX_FACT_CHARS)
    ] = Field(description="A fact to remember.", examples=["I am vegetarian."])


class Memory(BaseModel):
    id: int
    text: str
    created_at: datetime
