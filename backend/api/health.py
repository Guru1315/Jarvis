"""Is JARVIS running, and can it think?"""

import time

from fastapi import APIRouter, Request, Response, status

from backend import __version__
from backend.api.dependencies import OllamaDep, SettingsDep
from backend.errors import JarvisError
from backend.models.schemas import AppHealth, OllamaHealth

router = APIRouter(prefix="/health", tags=["health"])


@router.get("")
async def app_health(request: Request) -> AppHealth:
    """The server itself. This works even when Ollama is down."""
    uptime = time.monotonic() - request.app.state.started_at
    return AppHealth(
        status="ok", service="JARVIS", version=__version__, uptime_seconds=round(uptime, 1)
    )


@router.get("/ollama", responses={503: {"model": OllamaHealth}})
async def ollama_health(
    settings: SettingsDep, ollama: OllamaDep, response: Response
) -> OllamaHealth:
    """Ollama and the model. Returns 200 when JARVIS can chat and 503 when it cannot."""
    model = settings.model
    try:
        version = await ollama.version()
        all_installed = await ollama.installed_models()
        installed = _with_tag(model) in all_installed
        loaded = _with_tag(model) in await ollama.loaded_models()
    except JarvisError as error:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return OllamaHealth(
            status="unavailable",
            ollama_url=ollama.base_url,
            model=model,
            search_model=settings.search_model,
            message=error.message,
            hint=error.hint,
        )

    if not installed:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return OllamaHealth(
        status="ok" if installed else "model_not_installed",
        ollama_url=ollama.base_url,
        ollama_version=version,
        model=model,
        model_installed=installed,
        model_loaded=loaded,
        search_model=settings.search_model,
        search_model_installed=_with_tag(settings.search_model) in all_installed,
        message=(
            f"Ollama is running and '{model}' is ready."
            if installed
            else f"Ollama is running, but '{model}' is not installed."
        ),
        hint=None if installed else f"Install it with: ollama pull {model}",
    )


def _with_tag(model: str) -> str:
    """Ollama lists 'qwen3' as 'qwen3:latest'."""
    return model if ":" in model else f"{model}:latest"
