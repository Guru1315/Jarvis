"""All configuration in one place, read from environment variables or .env."""

import re
from pathlib import Path
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from backend.models.action import ActionKind

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Kept free for the finished thought that JARVIS adds to a request, and because the
# number of tokens in a message is only an estimate.
CONTEXT_MARGIN_TOKENS = 200
# The instructions, what JARVIS remembers and a short question must always fit.
MIN_PROMPT_TOKENS = 768
MIN_SECRET_CHARS = 32
# These addresses always mean the computer itself. No other device can use them.
LOOPBACK_NAMES = ("127.0.0.1", "localhost", "::1")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="JARVIS_",
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,  # An error must never print the secret.
    )

    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    # The name under which your other devices reach JARVIS, for example laptop.tail1234.ts.net.
    remote_name: str = ""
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

    # What JARVIS can do outside this computer: the addresses of your flows in Activepieces, and
    # the secret that JARVIS signs every message with. Empty means that it is not set up.
    email_webhook: str = ""
    calendar_webhook: str = ""
    sheet_webhook: str = ""
    webhook_secret: SecretStr = SecretStr("")

    # Commands such as "Open YouTube" or "Lock my laptop" for the computer that JARVIS runs on.
    # Only on Windows. Everybody who is signed in to JARVIS can use them.
    control_computer: bool = False

    @property
    def names(self) -> tuple[str, ...]:
        """What may be in the address bar. JARVIS refuses to answer under any other name."""
        return (*LOOPBACK_NAMES, *filter(None, [self.remote_name]))

    @property
    def reachable_from_outside(self) -> bool:
        """Can another device reach JARVIS? Then it needs a password."""
        return self.host not in LOOPBACK_NAMES or bool(self.remote_name)

    @property
    def log_file(self) -> Path:
        return self.database.parent / "logs" / "jarvis.log"

    @property
    def stop_file(self) -> Path:
        """A server without a window stops when this file appears."""
        return self.database.with_suffix(".stop")

    @property
    def webhooks(self) -> dict[ActionKind, str]:
        """The actions that are set up."""
        addresses: dict[ActionKind, str] = {
            "email": self.email_webhook,
            "event": self.calendar_webhook,
            "row": self.sheet_webhook,
        }
        return {kind: address for kind, address in addresses.items() if address}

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

    @field_validator("remote_name")
    @classmethod
    def _only_the_name(cls, name: str) -> str:
        """Also accept the whole address, as Tailscale shows it."""
        name = name.strip().lower().removeprefix("https://").rstrip("/").rstrip(".")
        if name and not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", name):
            raise ValueError("must be a name such as laptop.tail1234.ts.net")
        return name

    @field_validator("email_webhook", "calendar_webhook", "sheet_webhook")
    @classmethod
    def _check_webhook(cls, address: str) -> str:
        address = address.strip().rstrip("/").removesuffix("/sync")
        if not address:
            return ""
        parts = urlsplit(address)
        local = parts.hostname in LOOPBACK_NAMES
        if parts.scheme != "https" and not (local and parts.scheme == "http"):
            raise ValueError("must start with https://, so that nobody can read it on the way")
        if not parts.hostname or parts.username or parts.query or address.endswith("/test"):
            raise ValueError('must be the "Live URL" of the flow, without anything added to it')
        return address

    @model_validator(mode="after")
    def _webhooks_need_a_secret(self) -> Self:
        length = len(self.webhook_secret.get_secret_value())
        if self.webhooks and length < MIN_SECRET_CHARS:
            raise ValueError(
                f"JARVIS_WEBHOOK_SECRET must have at least {MIN_SECRET_CHARS} characters. "
                'See "Let JARVIS act for you" in the README.'
            )
        return self

    @model_validator(mode="after")
    def _prompt_must_fit(self) -> Self:
        if self.prompt_tokens(think=True) < MIN_PROMPT_TOKENS:
            raise ValueError(
                "JARVIS_CONTEXT_TOKENS is too small for JARVIS_MAX_REPLY_TOKENS plus "
                f"JARVIS_THINK_TOKENS: at least {MIN_PROMPT_TOKENS} tokens must be left "
                "for the conversation."
            )
        return self
