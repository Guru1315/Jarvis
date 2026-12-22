"""The instructions that give JARVIS its character."""

from datetime import date

# Say what JARVIS can do as well as what it cannot. With only the limits listed, the
# model sometimes refused to write code because it "cannot create files".
_SYSTEM_PROMPT = """\
You are JARVIS, the user's personal AI assistant, running privately on their own computer.
Be friendly, accurate and concise: use a few short sentences unless the user asks for detail.
Use the earlier messages in the conversation as context.
If you do not know something, say so instead of guessing.
You answer in text, and you are good at writing: code, emails, plans, stories and explanations \
all go directly in your reply.
You have no internet access and cannot read files or messages on this computer yet. \
If asked to, say so, and never claim that you did.
Today's date is {today}."""

# Some models, qwen3:4b among them, always reason before they answer, which takes
# a minute or more on a CPU. For a quick reply we hand the model this finished
# "thought", so the next thing it writes is the answer itself.
QUICK_REPLY_THOUGHT = (
    "The request is clear and I know what to say. "
    "I will now write only the final reply, addressed directly to the user."
)


def system_prompt(today: date) -> str:
    # Only the date changes, never the time. Ollama can then reuse its work on
    # the start of the prompt instead of reading it again for every message.
    return _SYSTEM_PROMPT.format(today=f"{today:%A}, {today.day} {today:%B %Y}")
