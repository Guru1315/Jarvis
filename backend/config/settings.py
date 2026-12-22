"""All configuration in one place, read from environment variables or .env."""

from pathlib import Path
from typing import Literal, Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Kept free for the finished thought that JARVIS adds to a request, and because the
# number of tokens in a message is only an estimate.
CONTEXT_MARGIN_TOKENS = 200
# The instructions and a short question must always fit.
MIN_PROMPT_TOKENS = 512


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

    ollama_url: str = "http://127.0.0.1:11434"
    model: str = Field(default="qwen3:4b", min_length=1)
    keep_alive: str = "10m"
    timeout_seconds: float = Field(default=180, gt=0)

    context_tokens: int = Field(default=4096, ge=1024)
    max_reply_tokens: int = Field(default=400, ge=16)
    think_tokens: int = Field(default=400, ge=16)

    max_message_chars: int = Field(default=4000, ge=1)
    max_conversations: int = Field(default=200, ge=1)

    def prompt_tokens(self, think: bool) -> int:
        """Tokens left for instructions, history and the new message."""
        reserved = self.max_reply_tokens + CONTEXT_MARGIN_TOKENS
        if think:
            reserved += self.think_tokens
        return self.context_tokens - reserved

    @model_validator(mode="after")
    def _prompt_must_fit(self) -> Self:
        if self.prompt_tokens(think=True) < MIN_PROMPT_TOKENS:
            raise ValueError(
                "JARVIS_CONTEXT_TOKENS is too small for JARVIS_MAX_REPLY_TOKENS plus "
                f"JARVIS_THINK_TOKENS: at least {MIN_PROMPT_TOKENS} tokens must be left "
                "for the conversation."
            )
        return self
