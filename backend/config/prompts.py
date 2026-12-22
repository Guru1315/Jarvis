"""The instructions that give JARVIS its character."""

from collections.abc import Sequence
from datetime import date

from backend.models.memory import Preferences

# Say what JARVIS can do as well as what it cannot. With only the limits listed, the
# model sometimes refused to write code because it "cannot create files".
_INSTRUCTIONS = """\
You are JARVIS, the user's personal AI assistant, running privately on their own computer.
Be friendly, accurate and concise. {reply_length}
Use the earlier messages in the conversation as context.
The user can type or speak. You receive spoken words as text, so a word may be misheard, \
and your replies can be read aloud.
If you do not know something, say so instead of guessing.
You answer in text, and you are good at writing: code, emails, plans, stories and explanations \
all go directly in your reply.
You have no internet access and cannot read files, messages or other conversations. \
If asked to, say so, and never claim that you did.
Today's date is {today}."""

_REPLY_LENGTHS = {
    "short": "Answer in one or two short sentences unless the user asks for more.",
    "normal": "Use a few short sentences unless the user asks for detail.",
    "detailed": "Answer thoroughly: explain the reasons and give an example where it helps.",
}

# Some models, qwen3:4b among them, always reason before they answer, which takes
# a minute or more on a CPU. For a quick reply we hand the model this finished
# "thought", so the next thing it writes is the answer itself.
QUICK_REPLY_THOUGHT = (
    "The request is clear and I know what to say. "
    "I will now write only the final reply, addressed directly to the user."
)

# Sent as if the user had asked, when a conversation gets too long for the model.
NOTES_REQUEST = (
    "Write short notes on our conversation so far, for your own memory. List the facts, "
    "decisions, numbers, names and wishes I mentioned, and any open question. Keep what still "
    "matters from your earlier notes. Use at most 8 short bullet points, and add nothing that "
    "was not said."
)


def system_prompt(
    today: date, preferences: Preferences, facts: Sequence[str] = (), notes: str = ""
) -> str:
    """Put the instructions together.

    Everything here is the start of what the model reads. Ollama can reuse its work on a
    start that stays the same, so nothing in it may change without need: it has the date,
    but not the time.
    """
    parts = [
        _INSTRUCTIONS.format(
            reply_length=_REPLY_LENGTHS[preferences.reply_length],
            today=f"{today:%A}, {today.day} {today:%B %Y}",
        )
    ]
    if preferences.name:
        parts.append(f"The user wants to be called {preferences.name}.")
    if facts:
        # The user wrote these, so "I" in them is the user and not JARVIS.
        saved = "\n".join(f'- "{fact}"' for fact in facts)
        parts.append(f"The user asked you to remember these facts, in the user's words:\n{saved}")
    if notes:
        parts.append(f"Your notes on the earlier part of this conversation:\n{notes}")
    return "\n\n".join(parts)
