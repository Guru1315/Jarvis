"""Prepares an email, a calendar event or a row for a sheet, for you to check.

The work is split by what each side is good at. The model writes: the text of an email, or a
short title. JARVIS itself finds everything that must not be wrong: addresses, dates, times and
amounts. What it cannot find stays empty.
"""

import re
from collections.abc import Callable
from contextlib import aclosing
from datetime import datetime

from backend.config.prompts import (
    change_email_request,
    email_request,
    row_request,
    subject_request,
    title_request,
)
from backend.config.settings import Settings
from backend.errors import DraftTooLong
from backend.models.action import Action, ActionKind, Draft
from backend.models.conversation import Conversation
from backend.services.context import ContextBuilder
from backend.services.draft_replies import without_corrections
from backend.services.memory import MemoryService
from backend.services.ollama_client import ThinkingSupport
from backend.services.requests import (
    changes_only_the_address,
    find_addresses,
    find_amount,
    find_corrected_amount,
    find_known_addresses,
    only_passes_on,
    passes_on,
)
from backend.services.when import find_shift, find_when
from backend.services.writer import Writer

USUAL_MINUTES = "60"
# A longer text does not fit into what the model can read at once.
_MOST_CHARS_TO_REWRITE = 6000
_TITLE_TOKENS = 40
_ENOUGH_FOR_A_SUBJECT = 1500
_LONGEST_TITLE = 100
_SUBJECT = re.compile(r"\W*subject\W*:[ \t*]*(.*)", re.IGNORECASE)
# Small models like to leave gaps such as "[Your Name]", even when told not to.
_ONLY_A_GAP = re.compile(r"^[ \t]*\[[^\]\n]{2,40}\][ \t,.]*$\n?", re.MULTILINE)

_NAMELESS = re.compile(r"^(?:hi|hello|dear|hey) \[[^\]\n]{2,40}\]", re.IGNORECASE | re.MULTILINE)
_SPACES_AT_THE_END = re.compile(r"[ \t]+$", re.MULTILINE)
# It is your email, not one from JARVIS.
_SIGNED_BY_JARVIS = re.compile(r"\n\W*jarvis\W*$", re.IGNORECASE)
_MARKDOWN = re.compile(r"\*\*|__|^#+ +", re.MULTILINE)
# "Dentist on Tuesday at 3 pm" is just "Dentist": the calendar shows the rest.
_WHEN_AT_THE_END = re.compile(
    r"(?:[\s,]+(?:(?:on|at|in|for|next|this) )*(?:(?:today|tomorrow|tonight|"
    r"(?:mon|tues|wednes|thurs|fri|satur|sun)day)(?: (?:morning|afternoon|evening|night))?"
    r"|\d{1,2}(?:[:.]\d\d)? ?[ap]\.?m\.?|\d{1,2}:\d\d|(?<=at )\d{1,2}"
    r"|(?:\d{1,3}|an?|half an|one|two) (?:min(?:ute)?s?|h(?:ou)?rs?)))+$",
    re.IGNORECASE,
)


class Drafter:
    def __init__(
        self,
        settings: Settings,
        context: ContextBuilder,
        memory: MemoryService,
        writer: Writer,
        now: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._settings = settings
        self._context = context
        self._memory = memory
        self._writer = writer
        self._now = now

    async def draft(
        self,
        kind: ActionKind,
        request: str,
        conversation: Conversation,
        support: ThinkingSupport,
        earlier: Action | None = None,
    ) -> Draft:
        """Prepare an action, or change the one you were shown before."""
        write = {"email": self._email, "event": self._event, "row": self._row}[kind]
        return await write(request, conversation, support, earlier.fields if earlier else {})

    async def _email(
        self,
        request: str,
        conversation: Conversation,
        support: ThinkingSupport,
        old: dict[str, str],
    ) -> Draft:
        addresses = find_addresses(request) or find_known_addresses(
            request, (fact.text for fact in self._memory.facts())
        )
        if old and changes_only_the_address(request):
            return Draft("email", old | {"to": ", ".join(addresses)})
        name = self._memory.preferences.name
        if len(old.get("text", "")) > _MOST_CHARS_TO_REWRITE:
            raise DraftTooLong(
                "This email is too long for me to rewrite.", "You can change it on the page."
            )
        if old:
            prompt = change_email_request(request, old["subject"], old["text"], name)
        else:
            subject, text = _earlier_text(conversation) if passes_on(request) else ("", "")
            if text and (only_passes_on(request) or len(text) > _MOST_CHARS_TO_REWRITE):
                # Copied word for word. The model would leave things out, or invent new ones.
                tokens = 0
                if not subject:
                    text = "\n\n".join(filter(None, ("Hello,", text, name)))
                    subject, tokens = await self._title(
                        conversation, subject_request(text[:_ENOUGH_FOR_A_SUBJECT]), support
                    )
                return Draft(
                    "email", {"to": ", ".join(addresses), "subject": subject, "text": text}, tokens
                )
            prompt = email_request(request, name, text)
        written, tokens = await self._write(
            conversation, prompt, support, self._settings.max_reply_tokens
        )
        subject, text = _split_email(written)
        return Draft(
            "email",
            {
                "to": ", ".join(addresses) or old.get("to", ""),
                "subject": subject or old.get("subject", ""),
                "text": text or old.get("text", ""),
            },
            tokens,
        )

    async def _event(
        self,
        request: str,
        conversation: Conversation,
        support: ThinkingSupport,
        old: dict[str, str],
    ) -> Draft:
        shift = find_shift(request)
        if shift and old.get("date") and old.get("time"):
            moment = datetime.fromisoformat(f"{old['date']}T{old['time']}") + shift
            return Draft("event", old | {"date": f"{moment.date()}", "time": f"{moment:%H:%M}"})
        when = find_when(request, self._now())
        fields = {
            "title": old.get("title", ""),
            "date": when.day.isoformat() if when.day else old.get("date", ""),
            "time": f"{when.start:%H:%M}" if when.start else old.get("time", ""),
            "minutes": str(when.minutes) if when.minutes else old.get("minutes", USUAL_MINUTES),
        }
        if old and (when.day or when.start or when.minutes):
            return Draft("event", fields)  # "Move it to 4 pm" says nothing about the title.
        title, tokens = await self._title(
            conversation, title_request(request, old.get("title", "")), support
        )
        fields["title"] = _WHEN_AT_THE_END.sub("", title) or title
        return Draft("event", fields, tokens)

    async def _row(
        self,
        request: str,
        conversation: Conversation,
        support: ThinkingSupport,
        old: dict[str, str],
    ) -> Draft:
        now = self._now()
        day = find_when(request, now).day
        amount = find_amount(request)
        if old and not day:
            amount = find_corrected_amount(request)
        fields = {
            "date": day.isoformat() if day else old.get("date", now.date().isoformat()),
            "text": old.get("text", ""),
            "amount": amount or old.get("amount", ""),
        }
        if old and (day or amount):
            return Draft("row", fields)
        fields["text"], tokens = await self._title(
            conversation, row_request(request, old.get("text", "")), support
        )
        return Draft("row", fields, tokens)

    async def _title(
        self, conversation: Conversation, prompt: str, support: ThinkingSupport
    ) -> tuple[str, int]:
        written, tokens = await self._write(conversation, prompt, support, _TITLE_TOKENS)
        first_line = next((line for line in written.splitlines() if line.strip()), "")
        return first_line.strip(" \t*_#\"'“”.")[:_LONGEST_TITLE], tokens

    async def _write(
        self, conversation: Conversation, prompt: str, support: ThinkingSupport, max_tokens: int
    ) -> tuple[str, int]:
        messages = self._context.fit(conversation, prompt, think=False)
        text = ""
        tokens = 0
        writing = self._writer.write(messages, support, think=False, max_tokens=max_tokens)
        async with aclosing(writing) as chunks:
            async for chunk in chunks:
                text += chunk.content
                tokens += chunk.reply_tokens
        return text.strip(), tokens


def _split_email(written: str) -> tuple[str, str]:
    """Take the subject from the first line, and leave out gaps that nobody filled in."""
    first, _, rest = written.partition("\n")
    if found := _SUBJECT.match(first):
        subject, text = found[1].strip(" *\"'“”"), rest
    else:
        subject, text = "", written
    text = _SPACES_AT_THE_END.sub("", _NAMELESS.sub("Hello", text)).strip()
    text = _SIGNED_BY_JARVIS.sub("", text)
    return subject, _ONLY_A_GAP.sub("", text).strip()


def _earlier_text(conversation: Conversation) -> tuple[str, str]:
    """What "that" means in "Email that to Asha": the last reply, or the email it prepared."""
    if not conversation.messages:
        return "", ""
    last = conversation.messages[-1]
    for action in last.actions:
        if action.kind == "email":
            return action.fields["subject"], action.fields["text"]
    if last.actions:
        return "", ""
    subject, text = _split_email(without_corrections(last.content))
    return subject, _MARKDOWN.sub("", text)
