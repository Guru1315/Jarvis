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


class StorageFailed(JarvisError):
    status_code = 500
    code = "storage_failed"


class MemoryNotFound(JarvisError):
    status_code = 404
    code = "memory_not_found"


class MemoryFull(JarvisError):
    status_code = 409
    code = "memory_full"


class MemoryTooLong(JarvisError):
    status_code = 422
    code = "memory_too_long"


class ConversationNotFound(JarvisError):
    status_code = 404
    code = "conversation_not_found"


class ConversationBusy(JarvisError):
    status_code = 409
    code = "conversation_busy"


class MessageTooLong(JarvisError):
    status_code = 422
    code = "message_too_long"


class SpeechNotInstalled(JarvisError):
    status_code = 503
    code = "speech_not_installed"


class SpeechFailed(JarvisError):
    status_code = 500
    code = "speech_failed"


class InvalidRecording(JarvisError):
    status_code = 422
    code = "invalid_recording"


class RecordingTooLarge(JarvisError):
    status_code = 413
    code = "recording_too_large"


class DocumentNotFound(JarvisError):
    status_code = 404
    code = "document_not_found"


class InvalidDocument(JarvisError):
    status_code = 422
    code = "invalid_document"


class DocumentTooLarge(JarvisError):
    status_code = 413
    code = "document_too_large"


class ActionNotFound(JarvisError):
    status_code = 404
    code = "action_not_found"


class InvalidAction(JarvisError):
    status_code = 422
    code = "invalid_action"


class DraftTooLong(JarvisError):
    status_code = 422
    code = "draft_too_long"


class ActionNotReady(JarvisError):
    status_code = 409
    code = "action_not_ready"


class ActionNotWaiting(JarvisError):
    status_code = 409
    code = "action_not_waiting"


class ActionUnclear(JarvisError):
    status_code = 409
    code = "action_unclear"


class ForeignPage(JarvisError):
    status_code = 403
    code = "foreign_page"


class UnknownAddress(JarvisError):
    status_code = 400
    code = "unknown_address"


class LoginNeeded(JarvisError):
    status_code = 401
    code = "login_needed"


class WrongPassword(JarvisError):
    status_code = 401
    code = "wrong_password"


class PasswordNeeded(JarvisError):
    status_code = 403
    code = "password_needed"


class TooManyAttempts(JarvisError):
    status_code = 429
    code = "too_many_attempts"


class DeviceNotFound(JarvisError):
    status_code = 404
    code = "device_not_found"


class RequestTooLarge(JarvisError):
    status_code = 413
    code = "request_too_large"
