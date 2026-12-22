"""Where conversations live.

Phase 1 keeps them in memory, so they are gone when the server stops. Phase 3 replaces
this class with one backed by SQLite that has the same methods.
"""

from uuid import uuid4

from backend.models.conversation import Conversation, Message
from backend.errors import ConversationNotFound


class InMemoryConversationStore:
    def __init__(self, max_conversations: int) -> None:
        self._max_conversations = max_conversations
        self._conversations: dict[str, Conversation] = {}

    def create(self) -> Conversation:
        conversation = Conversation(id=uuid4().hex)
        self._conversations[conversation.id] = conversation
        self._forget_oldest()
        return conversation

    def get(self, conversation_id: str) -> Conversation:
        try:
            return self._conversations[conversation_id]
        except KeyError:
            raise ConversationNotFound(
                "That conversation does not exist.",
                "Conversations are forgotten when JARVIS restarts. "
                "Leave out conversation_id to start a new one.",
            ) from None

    def list_recent(self) -> list[Conversation]:
        """Conversations that contain messages, the most recently used first."""
        return [item for item in reversed(self._conversations.values()) if item.messages]

    def add_turn(
        self, conversation: Conversation, question: str, answer: str, stopped: bool = False
    ) -> None:
        """Save a question together with its answer, so a question is never left alone."""
        conversation.messages.append(Message("user", question))
        conversation.messages.append(Message("assistant", answer, stopped=stopped))
        # Move it to the end: the front of the dict is the least recently used.
        if self._conversations.pop(conversation.id, None):
            self._conversations[conversation.id] = conversation

    def delete(self, conversation_id: str) -> None:
        self.get(conversation_id)
        del self._conversations[conversation_id]

    def _forget_oldest(self) -> None:
        excess = len(self._conversations) - self._max_conversations
        idle = [key for key, item in self._conversations.items() if not item.busy]
        # The newest conversation is last and has no messages yet, so never drop it.
        for key in idle[:-1][: max(excess, 0)]:
            del self._conversations[key]
