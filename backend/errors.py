"""Problems JARVIS expects and can explain. The API turns them into responses."""


class JarvisError(Exception):
    status_code = 500
    code = "internal_error"

    def __init__(self, message: str, hint: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint

    def to_dict(self) -> dict[str, str | None]:
        return {"code": self.code, "message": self.message, "hint": self.hint}


class OllamaUnavailable(JarvisError):
    status_code = 503
    code = "ollama_unavailable"


class ModelNotInstalled(JarvisError):
    status_code = 503
    code = "model_not_installed"


class OllamaTimeout(JarvisError):
    status_code = 504
    code = "ollama_timeout"


class OllamaFailed(JarvisError):
    status_code = 502
    code = "ollama_failed"


class ConversationNotFound(JarvisError):
    status_code = 404
    code = "conversation_not_found"


class ConversationBusy(JarvisError):
    status_code = 409
    code = "conversation_busy"


class MessageTooLong(JarvisError):
    status_code = 422
    code = "message_too_long"
