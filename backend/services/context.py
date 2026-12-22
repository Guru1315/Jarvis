"""Decide how much of a conversation the model gets to see.

A model remembers nothing between requests. It appears to remember because we send
the earlier messages again each time. Its context window is limited, so once a
conversation gets long, the oldest messages have to be left out.
"""

from collections.abc import Sequence

from backend.models.conversation import Message

# Each message is wrapped in a few extra tokens that mark who is speaking.
TOKENS_PER_MESSAGE = 5
MESSAGES_PER_TURN = 2


def estimate_tokens(text: str) -> int:
    """Estimate on the high side: about one token for every three bytes.

    English averages about four letters per token. Scripts such as Tamil or Hindi use
    three bytes per letter and far more tokens, so counting bytes covers both.
    """
    return len(text.encode("utf-8")) // 3 + 1 + TOKENS_PER_MESSAGE


def first_visible_message(messages: Sequence[Message], start: int, budget: int) -> int:
    """Return the index of the oldest message to send, moving on from `start` if needed.

    When the history no longer fits, this drops down to half the budget instead of
    removing just enough. Ollama only re-reads a prompt from the first change onwards.
    Trimming a little every time would change the beginning on every message and force
    a full re-read, which can take a minute on a CPU. Trimming a lot, rarely,
    keeps most replies fast.
    """
    used = sum(estimate_tokens(message.content) for message in messages[start:])
    if used <= budget:
        return start
    while start < len(messages) and used > budget // 2:
        for message in messages[start : start + MESSAGES_PER_TURN]:
            used -= estimate_tokens(message.content)
        start += MESSAGES_PER_TURN
    return min(start, len(messages))
