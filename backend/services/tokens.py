"""Estimate how much of the model's context window a text will use."""

# Each message is wrapped in a few extra tokens that mark who is speaking.
TOKENS_PER_MESSAGE = 5


def estimate_tokens(text: str) -> int:
    """Estimate on the high side: about one token for every three bytes.

    English averages about four letters per token. Scripts such as Tamil or Hindi use
    three bytes per letter and far more tokens, so counting bytes covers both.
    """
    return len(text.encode("utf-8")) // 3 + 1 + TOKENS_PER_MESSAGE
