"""All configuration in one place, read from environment variables or .env."""

from pathlib import Path
from typing import Literal, Self

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Kept free for the finished thought that JARVIS adds to a request, and because the
# number of tokens in a message is only an estimate.
CONTEXT_MARGIN_TOKENS = 200
# The instructions, what JARVIS remembers and a short question must always fit.
MIN_PROMPT_TOKENS = 768


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="JARVIS_",
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    # Host names a browser may use to reach JARVIS. Refusing any other name stops
    # a malicious website from pointing its own domain at this local server.
    allowed_hosts: list[str] = ["127.0.0.1", "localhost"]
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # Everything JARVIS remembers. A relative path starts at the project folder.
    database: Path = PROJECT_ROOT / "data" / "jarvis.db"

    ollama_url: str = "http://127.0.0.1:11434"
    model: str = Field(default="qwen3:4b", min_length=1)
    keep_alive: str = "10m"
    timeout_seconds: float = Field(default=180, gt=0)

    context_tokens: int = Field(default=4096, ge=1024)
    max_reply_tokens: int = Field(default=400, ge=16)
    think_tokens: int = Field(default=400, ge=16)

    max_message_chars: int = Field(default=4000, ge=1)

    # Where scripts/get_speech_model.py puts the speech model.
    speech_model: Path = PROJECT_ROOT / "models" / "speech"
    # More are not faster, and get in the way when the chat model works at the same time.
    speech_threads: int = Field(default=2, ge=1)
    speech_keep_loaded_seconds: float = Field(default=300, ge=0)

    # A small model that compares meanings, to find the right passages in your documents.
    search_model: str = Field(default="snowflake-arctic-embed:s", min_length=1)
    # What this model wants to see in front of a question. Other models want something else.
    search_prefix: str = "Represent this sentence for searching relevant passages: "
    max_document_mb: int = Field(default=50, ge=1)
    max_document_pages: int = Field(default=500, ge=1)

    def prompt_tokens(self, think: bool) -> int:
        """Tokens left for instructions, history and the new message."""
        reserved = self.max_reply_tokens + CONTEXT_MARGIN_TOKENS
        if think:
            reserved += self.think_tokens
        return self.context_tokens - reserved

    @property
    def memory_tokens(self) -> int:
        """The most that saved facts may use. The rest is for the conversation."""
        return self.prompt_tokens(think=True) // 4

    @property
    def passage_tokens(self) -> int:
        """The most that passages from documents may use when you ask a question."""
        return self.prompt_tokens(think=True) // 4

    @property
    def overview_tokens(self) -> int:
        """The most of a document that is read at once to summarise it."""
        return self.prompt_tokens(think=True) // 2

    @property
    def document_notes_tokens(self) -> int:
        """The most that notes on a document may use when the summary is written from them."""
        return self.prompt_tokens(think=True) * 2 // 3

    @property
    def notes_tokens(self) -> int:
        """The most that notes on a long conversation may use."""
        return min(200, self.prompt_tokens(think=True) // 8)

    @field_validator("database", "speech_model")
    @classmethod
    def _start_at_the_project(cls, path: Path) -> Path:
        return PROJECT_ROOT / path  # An absolute path stays as it is.

    @model_validator(mode="after")
    def _prompt_must_fit(self) -> Self:
        if self.prompt_tokens(think=True) < MIN_PROMPT_TOKENS:
            raise ValueError(
                "JARVIS_CONTEXT_TOKENS is too small for JARVIS_MAX_REPLY_TOKENS plus "
                f"JARVIS_THINK_TOKENS: at least {MIN_PROMPT_TOKENS} tokens must be left "
                "for the conversation."
            )
        return self
