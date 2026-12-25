"""What JARVIS itself says about drafts. The model never gets to say that something was sent."""

import re
from collections.abc import Sequence
from datetime import datetime

from backend.models.action import Action, ActionKind, Draft
from backend.services.requests import (
    asks_for_change,
    find_addresses,
    find_corrected_amount,
    may_correct,
)
from backend.services.when import find_shift, find_when

LABELS: dict[ActionKind, str] = {
    "email": "Writing the email",
    "event": "Preparing the event",
    "row": "Preparing the row",
    "computer": "Preparing the button",
}

_THINGS = {"email": "email", "event": "event", "row": "row for your sheet"}
_GAP = re.compile(r"\[[^\]\n]{2,40}\]")
_ATTACHMENT = re.compile(r"\battach(?:ed|ment|ments|ing)?\b", re.IGNORECASE)


def draft_to_change(message: str, shown: Sequence[Action]) -> Action | None:
    """The draft that "Make it shorter" or "It was 95 rupees" is about, if there is one."""
    waiting = {
        action.kind: action
        for action in shown
        if action.status == "waiting" and action.kind != "computer"
    }
    asks = asks_for_change(message)
    if not waiting or not (asks or may_correct(message)):
        return None
    when = find_when(message, datetime.now())
    if "event" in waiting and (when.day or when.start or when.minutes or find_shift(message)):
        return waiting["event"]
    if "row" in waiting and (when.day or find_corrected_amount(message)):
        return waiting["row"]
    if "email" in waiting and find_addresses(message):
        return waiting["email"]
    return (waiting.get("email") or next(iter(waiting.values()))) if asks else None


PRESS_THE_BUTTON = (
    "Please press the button on the draft above. I only act when you press it, so that a word "
    "I misheard can never do anything."
)
_STILL_WAITING = "*Nothing was changed or sent. The draft above still waits for you.*"
_NO_DRAFT = (
    "*Nothing was prepared or sent with this reply. For a draft, start with words such as "
    '"Send an email to" or "Add to my calendar".*'
)
_ABOUT_DRAFTS = re.compile(
    r"\b(?:drafts?|button|approv\w+|updated?|changed?|corrected|moved|sent|added|scheduled)\b"
    r"|^[^\w\n]*(?:title|subject|amount|date):",
    re.IGNORECASE | re.MULTILINE,
)
_DID = (
    r"(?:sent|added|scheduled|prepared|booked|created|set|emailed|drafted|notified|informed|noted|"
    r"put|saved|marked|recorded|logged|entered|placed|blocked|reserved|arranged|updated|moved)"
)
_THING = (
    r"(?:e-?mail|message|calendar|diary|event|meeting|appointment|reminder|sheet|spreadsheet|row|"
    r"draft)"
)
_CLAIMS = re.compile(
    # "I've noted that in your calendar"
    rf"\bI(?:['’]ve| have)?(?: just| now| already| also)? {_DID}\b[^.\n]*\b{_THING}\b"
    # "Your email has been sent", "The meeting is now in your calendar"
    rf"|\byour (?:new )?{_THING}\b[^.\n]*\b(?:has|have|is|was)(?: now| been| already)* {_DID}\b"
    rf"|\b(?:has|have|is|was)(?: now| been| already)* (?:{_DID} )?(?:in|to|on) your {_THING}\b",
    re.IGNORECASE,
)


def set_right(answer: str, shown: Sequence[Action]) -> str:
    """What to add to an ordinary reply in which the model may claim to have acted.

    It cannot act, so this is true whatever it wrote.
    """
    if shown and _ABOUT_DRAFTS.search(answer):
        return _STILL_WAITING
    if not shown and _CLAIMS.search(answer):
        return _NO_DRAFT
    return ""


def without_corrections(answer: str) -> str:
    for correction in (_STILL_WAITING, _NO_DRAFT, _NOT_ON_THE_COMPUTER, _WHAT_I_CAN_DO):
        answer = answer.removesuffix(correction)
    return answer.rstrip()


_NOT_ON_THE_COMPUTER = (
    "*Nothing happened on your computer with this reply. For that, say only the command, for "
    'example "Open YouTube", "Set the volume to 50" or "Lock my laptop".*'
)
_PC = r"(?:computer|laptop|pc|desktop|screen)"
_CONTROLLED = re.compile(
    # "I've opened YouTube", "I am locking your laptop"
    r"\bI(?:['’](?:ve|m)| have| am)?(?: just| now| already| also)? "
    r"(?:open(?:ed|ing)|search(?:ed|ing)|launch(?:ed|ing)|lock(?:ed|ing)|(?:un)?mut(?:ed|ing)|"
    r"paus(?:ed|ing)|"
    r"press(?:ed|ing)|clos(?:ed|ing)|restart(?:ed|ing)|sh?ut(?:ting)? down|turn(?:ed|ing)|"
    r"lower(?:ed|ing)|rais(?:ed|ing)|increas(?:ed|ing)|reduc(?:ed|ing)|set|start(?:ed|ing))\b"
    rf"[^.\n]*\b(?:{_PC}|volume|sound|music|browser|app|program|website|youtube|"
    r"google|web|internet|tab|key)\b"
    # "Opening YouTube on your laptop", "Your laptop is locked now", "The volume is 50% now"
    r"|^\W*(?:opening|searching|launching|locking|muting|pausing|restarting|shutting down)\b"
    r"[^.\n]*\byour\b"
    # But not "If your laptop is locked"
    rf"|(?<!if )(?<!when )(?<!once )(?<!while )\byour {_PC} (?:is|has been) "
    r"(?:now )?(?:locked|muted|asleep|restarting|shutting down)\b"
    r"|\bthe volume (?:of your \w+ )?(?:is|has been)(?: now| set to| turned)* ?(?:\d|up|down)",
    re.IGNORECASE | re.MULTILINE,
)


_WHAT_I_CAN_DO = (
    "*I can open websites, programs and tabs, search the web, change the volume and lock your "
    "computer. I only did not recognise your message as a command. Say it in a few words, for "
    'example "Open a new tab in Chrome and search for tea".*'
)
# "I can't open tabs or search the web", "I don't have the ability to control your laptop"
_DENIED = re.compile(
    r"\bI(?:['’]m| am)? (?:can(?:['’]?t|not| not)|do(?:n['’]?t| not) have|(?:not able|unable) to)\b"
    r"[^.\n]*\b(?:open|search|tabs?|volume|lock|launch|browser|control)\b",
    re.IGNORECASE,
)


def set_right_about_the_computer(answer: str) -> str:
    """The model cannot open or change anything either. Only your own command can.

    It also likes to say that this is impossible, although it has been told otherwise.
    """
    if _CONTROLLED.search(answer):
        return _NOT_ON_THE_COMPUTER
    return _WHAT_I_CAN_DO if _DENIED.search(answer) else ""


_AFTERWARDS = {
    "sleep": "wake it up there",
    "restart": "sign in there again",
    "shut down": "switch it on there",
}


def introduce_power(command: str) -> str:
    """The reply above the button for sleep, restart and shutdown."""
    name = {"sleep": "put your computer to sleep"}.get(command, f"{command} your computer")
    return (
        f"Should I {name}? Please press the button. Afterwards I do not answer until you "
        f"{_AFTERWARDS[command]}."
    )


def introduce(drafts: Sequence[Draft], changed: bool) -> str:
    """The reply above the drafts."""
    things = " and the ".join(_THINGS[draft.kind] for draft in drafts)
    sentences = [f"Here is the {'changed ' if changed else ''}{things}."]
    for draft in drafts:
        fields = draft.fields
        if draft.kind == "email":
            if not fields["to"]:
                sentences.append("I do not know the email address, so please add it.")
            if gap := _GAP.search(fields["text"]):
                sentences.append(f"The text still has a gap to fill in: {gap[0]}.")
            if _ATTACHMENT.search(fields["text"]):
                sentences.append("The text mentions an attachment, but I cannot attach files.")
        if draft.kind == "event":
            missing = [
                name for name, key in (("date", "date"), ("start time", "time")) if not fields[key]
            ]
            if missing:
                sentences.append(f"Please add the {' and the '.join(missing)}.")
    sentences.append("Nothing happens until you approve it.")
    return " ".join(sentences)
