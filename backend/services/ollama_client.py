"""The only module that talks to Ollama. It turns network trouble into clear errors."""

import json
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import httpx2

from backend.errors import (
    ModelNotInstalled,
    OllamaFailed,
    OllamaTimeout,
    OllamaUnavailable,
)

CONNECT_TIMEOUT_SECONDS = 5
STATUS_TIMEOUT_SECONDS = 10


@dataclass(frozen=True)
class ThinkingSupport:
    """Whether a model can reason before answering, and whether that can be turned off."""

    can_enable: bool
    can_disable: bool


@dataclass(frozen=True)
class ChatChunk:
    """One small piece of a reply, usually a single token."""

    content: str = ""
    thinking: str = ""
    done: bool = False
    done_reason: str | None = None
    prompt_tokens: int = 0
    reply_tokens: int = 0


class OllamaClient:
    def __init__(
        self,
        base_url: str,
        timeout_seconds: float,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._timeout_seconds = timeout_seconds
        self._http = httpx2.AsyncClient(
            base_url=self.base_url,
            timeout=httpx2.Timeout(timeout_seconds, connect=CONNECT_TIMEOUT_SECONDS),
            transport=transport,
            trust_env=False,  # A system proxy must never see local traffic.
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def version(self) -> str:
        return (await self._get("/api/version")).get("version", "unknown")

    async def installed_models(self) -> set[str]:
        return {entry["name"] for entry in (await self._get("/api/tags")).get("models", [])}

    async def loaded_models(self) -> set[str]:
        return {entry["name"] for entry in (await self._get("/api/ps")).get("models", [])}

    async def thinking_support(self, model: str) -> ThinkingSupport:
        """Look the model up. Also a quick check that Ollama is up and has the model."""
        with self._explain_errors(model, STATUS_TIMEOUT_SECONDS):
            response = await self._http.post(
                "/api/show", json={"model": model}, timeout=STATUS_TIMEOUT_SECONDS
            )
            response.raise_for_status()
            details = response.json()

        modes = (details.get("thinking") or {}).get("values")
        if modes is None:  # Ollama has no details, so rely on the general capability.
            can_think = "thinking" in details.get("capabilities", [])
            return ThinkingSupport(can_enable=can_think, can_disable=True)
        return ThinkingSupport(
            can_enable=any(mode is not False for mode in modes),
            can_disable=False in modes,
        )

    async def stream_chat(self, model: str, payload: dict[str, Any]) -> AsyncIterator[ChatChunk]:
        """Yield the reply piece by piece as the model writes it."""
        body = {"model": model, "stream": True, **payload}
        finished = False
        with self._explain_errors(model, self._timeout_seconds):
            async with self._http.stream("POST", "/api/chat", json=body) as response:
                if response.is_error:
                    await response.aread()  # Needed to read Ollama's error message.
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    data = json.loads(line)
                    if "error" in data:
                        raise OllamaFailed(f"Ollama stopped with an error: {data['error']}")
                    message = data.get("message") or {}
                    finished = bool(data.get("done"))
                    yield ChatChunk(
                        content=message.get("content") or "",
                        thinking=message.get("thinking") or "",
                        done=finished,
                        done_reason=data.get("done_reason"),
                        prompt_tokens=data.get("prompt_eval_count") or 0,
                        reply_tokens=data.get("eval_count") or 0,
                    )
        # Ollama can close a stream early and still report HTTP 200.
        if not finished:
            raise OllamaFailed("Ollama ended the reply before it was complete.", "Try again.")

    async def embed(self, model: str, texts: list[str], keep_alive: str) -> list[list[float]]:
        """Turn each text into a vector: a list of numbers that stands for its meaning."""
        with self._explain_errors(model, self._timeout_seconds):
            response = await self._http.post(
                "/api/embed", json={"model": model, "input": texts, "keep_alive": keep_alive}
            )
            response.raise_for_status()
            vectors = response.json().get("embeddings") or []
        if len(vectors) != len(texts):
            raise OllamaFailed(f"The search model '{model}' did not return a result for each text.")
        return vectors

    async def _get(self, path: str) -> dict[str, Any]:
        with self._explain_errors(None, STATUS_TIMEOUT_SECONDS):
            response = await self._http.get(path, timeout=STATUS_TIMEOUT_SECONDS)
            response.raise_for_status()
            return response.json()

    @contextmanager
    def _explain_errors(self, model: str | None, timeout_seconds: float) -> Iterator[None]:
        try:
            yield
        except (httpx2.ConnectError, httpx2.ConnectTimeout) as error:
            raise OllamaUnavailable(
                f"JARVIS cannot reach Ollama at {self.base_url}.",
                "Start the Ollama app, or run: ollama serve",
            ) from error
        except httpx2.TimeoutException as error:
            raise OllamaTimeout(
                f"Ollama sent nothing for {timeout_seconds:g} seconds.",
                "The computer may be busy. Try again, or raise JARVIS_TIMEOUT_SECONDS.",
            ) from error
        except httpx2.HTTPStatusError as error:
            if error.response.status_code == 404 and model:
                raise ModelNotInstalled(
                    f"The model '{model}' is not installed in Ollama.",
                    f"Install it with: ollama pull {model}",
                ) from error
            raise OllamaFailed(
                f"Ollama answered with an error ({error.response.status_code}): "
                f"{_error_text(error.response)}"
            ) from error
        except httpx2.TransportError as error:
            raise OllamaFailed(
                "The connection to Ollama broke during the request.",
                "Check that Ollama is still running, then try again.",
            ) from error
        except ValueError as error:  # Not valid JSON.
            raise OllamaFailed("Ollama sent a response JARVIS could not read.") from error


def _error_text(response: httpx2.Response) -> str:
    try:
        return str(response.json()["error"])
    except (ValueError, KeyError, TypeError):
        return "no details given"
