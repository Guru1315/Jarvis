"""Recognises when a message asks JARVIS to do something, and what it says about it.

These are fixed rules and not a decision by the model. They cost no time on ordinary messages,
and JARVIS never proposes to send something just because the model felt like it.
"""

import re
from collections.abc import Collection, Iterable

from backend.models.action import ActionKind

# How a request can begin. Every word has to end before the next one starts, so that there is only
# one way to read "Hey bro, can you please ..." and a long message cannot keep JARVIS busy.
POLITE = (
    r"(?:(?:hey|hi|hello|yo|ok|okay|alright|all right|well|so|listen|now|then|and|also|just|"
    r"please|pls|plz|kindly|quickly|jarvis|yes|yeah|yep|sure|great|cool|thanks|hmm|um|uh|"
    r"good (?:morning|afternoon|evening)|go ahead and|"
    r"bro|brother|buddy|dude|man|mate|boss|sir|friend|pal|bhai|yaar|da|macha|machan|machi|"
    r"(?:can|could|would|will) (?:you|u)|(?:i (?:want|need)|i'd like|i would like) (?:you|u) to|"
    r"let's)[\s,.!]+)*"
)
_ADDRESS = re.compile(r"[\w.+%-]+@[\w-]+(?:\.[\w-]+)+")
# "asha at example dot com" is how an address arrives when you say it.
_SPOKEN_ADDRESS = re.compile(r"\b([\w.+-]+) at ([\w-]+(?: dot [\w-]+)+)\b", re.IGNORECASE)

_MAIL = r"(?:e-?mails?|mails?)"
_EMAIL_REQUESTS = (
    # "Send an email to ...", but not "Send an email" alone or "Send me an email template".
    rf"(?:send|shoot|drop|fire off)\b.{{0,40}}?\b{_MAIL}\b"
    r"(?! (?:template|example|subject|address))\s+\w",
    rf"send (?!me\b).{{1,200}}\b(?:by|via|as an?|in an?|per) {_MAIL}\b",
    # "Email Ravi that ...", but not "Email addresses are ...".
    rf"{_MAIL} (?!(?:is|are|was|address(?:es)?|template|marketing|etiquette|subject|or|vs)\b)\w",
    r"(?:write|reply|answer) to \S+@",
    # "Let Asha know that ...", but not "Let me know ...".
    r"let (?!(?:me|us)\b)(?:[\w'-]+ ){1,3}?know\b",
    r"tell (?!(?:me|us)\b|(?:a|an|the) (?:story|joke|tale|truth)\b)(?:[\w'-]+ ){1,2}?"
    r"that (?:i|we|he|she|they|it|there|the|my|our|his|her|their)\b",
)
_WRITES_TO_AN_ADDRESS = re.compile(
    rf"{POLITE}(?:send|forward|write|draft|compose|reply|answer|tell|ask|inform|invite|let)\b",
    re.IGNORECASE,
)

_TIME_WORD = (
    r"\b(?:today|tomorrow|tonight|noon|mon|tues|wednes|thurs|fri|satur|sun)(?:day)?\b"
    r"|\bnext (?:week|month)\b|\bin (?:an?|\d+|two|three|four) (?:minutes?|hours?|days?|weeks?)\b"
    r"|\b\d{1,2}(?:[:.]\d\d)? ?(?:[ap]\.?m\b|o'?clock)|\b\d{1,2}:\d\d\b|\bat (?:\d|noon)"
    r"|\bon (?:the )?\d|\b\d{4}-\d\d-\d\d\b|\b\d{1,2}(?:st|nd|rd|th)\b|\b\d{1,2}/\d{1,2}\b"
    r"|\b(?:january|february|march|april|june|july|august|september|october|november|december)\b"
    r"|\bmay \d|\d may\b"
)
_CALENDAR_REQUESTS = (
    r"(?:add|put|create|schedule|book|set up|set|make|enter|save|note|block|plan)\b"
    r".*\b(?:calendar|diary)\b",
    rf"(?:schedule|create|add|set|set up|book|make|put|plan|arrange)\s+(?:[\w'-]+\s+){{0,3}}?"
    r"(?:event|appointment|meeting|call|reminder)\b(?! (?:agenda|notes|minutes|template))"
    rf".*(?:{_TIME_WORD})",
    rf"schedule\s+(?!for\b).*(?:{_TIME_WORD})",
    rf"remind me (?!(?:what|who|when|where|why|how|which|if|whether|again)\b).*(?:{_TIME_WORD})",
)
_SHEET_REQUESTS = (
    r"(?:add|put|enter|log|record|track|note|save|append|insert)\b"
    r"(?!.*\b(?:column|formula|chart|tab)\b)"
    r".*\b(?:(?:spread|google )?sheet|expenses?(?: list)?)\b",
)
_PATTERNS: dict[ActionKind, re.Pattern[str]] = {
    kind: re.compile(rf"{POLITE}(?:{'|'.join(requests)})", re.IGNORECASE)
    for kind, requests in (
        ("email", _EMAIL_REQUESTS), ("event", _CALENDAR_REQUESTS), ("row", _SHEET_REQUESTS)
    )
}  # fmt: skip
# "... and put it in my calendar" after another request.
_SECOND_REQUEST = re.compile(r"(?:,? (?:and|then|and then|and also|so)|[.,;!]) ", re.IGNORECASE)

_LEANS_ON_THE_REST = re.compile(r"\b(?:it|this|them|these|those)\b", re.IGNORECASE)

_CHANGES = re.compile(
    rf"{POLITE}(?:(?:no|actually|hmm|wait)[\s,.]+)*(?:please )?"
    r"(?:make|change|call|name|rename|correct|rewrite|shorten|add|remove|replace|mention|"
    r"say|use|move|set|put|include|"
    r"leave out|take out|drop|sign|start|end|begin|send|"
    r"it should|the \w+ should|not so|more|less)\b",
    re.IGNORECASE,
)
_ABOUT_THE_DRAFT = re.compile(
    r"\b(?:it|this|that|them|subject|e-?mail|text|title|time|date|length|amount|greeting|name|"
    r"sentence|line|short(?:er)?|long(?:er)?|friendl\w+|formal\w*|polite\w*|casual|tone|instead|"
    r"event|row|sorry|thanks|thank)\b|@",
    re.IGNORECASE,
)
MOST_CHARS_OF_A_CHANGE = 300
# "It was 95 rupees", "No, on Wednesday", "5 pm": a detail alone can correct a draft.
_CORRECTS = re.compile(
    rf"{POLITE}(?:(?:no|nope|oh|sorry|actually|wait|rather|better|hmm)[\s,.]+)*"
    r"(?:it|its|it's|that|that's|the|his|her|their|at|on|for|to|from|i mean|i meant|"
    r"make|only|just|not|an hour|half an|\d|₹|\$|€|£|rs|today|tomorrow|tonight|next|"
    r"(?:mon|tues|wednes|thurs|fri|satur|sun)day|\S+@)",
    re.IGNORECASE,
)
MOST_WORDS_OF_A_CORRECTION = 10
_APPROVING = frozenset(
    """
    yes yeah yep sure ahead send approve confirm good perfect correct add do
    """.split()
)
_AROUND_APPROVING = frozenset(
    """
    ok okay please now then and hey hi jarvis great thanks can could would will you i go
    it this that them off away look looks
    """.split()
)
# "Send it to ravi@example.org instead" changes the address and nothing else.
_ONLY_AN_ADDRESS = re.compile(
    r"(?:no|please|send|use|change|make|set|it|this|that|the|to|at|is|his|her|their|e-?mail|"
    r"address|instead|and|should|go|,|\.|!|\s)*",
    re.IGNORECASE,
)


_EARLIER_TEXT = (
    r"(?:(?:that|this|these|those|it|them)|(?:the|this|that|these|those|your) (?:[\w-]+ )?"
    r"(?:summary|list|tips|answer|reply|response|text|ideas?|plan|recipe|poem|draft|e-?mail|"
    r"message|"
    r"letter|translation|notes|steps|version|story|explanation|table))"
)
_PASSES_ON = re.compile(
    rf"{POLITE}(?:{_MAIL}|send|forward|share) {_EARLIER_TEXT}\b"
    r"(?! (?:i|we|he|she|they|you|my|our|the)\b)"
    rf"|{POLITE}(?:send|write|{_MAIL})\b.* with {_EARLIER_TEXT}[.!]?$",
    re.IGNORECASE,
)
_ONLY_PASSES_ON = re.compile(
    rf"{POLITE}(?:{_MAIL}|send|forward|share|write)"
    rf"(?: {_EARLIER_TEXT}| an? {_MAIL}| with {_EARLIER_TEXT}| (?:to|for) \S+@\S+"
    r"| (?:to|for) (?:(?:my|the|our) )?[\w'-]+| (?:by|via|as an?|in an?) e-?mail| please| now| too"
    r"| as well| instead)+[\s.!]*",
    re.IGNORECASE,
)


def passes_on(message: str) -> bool:
    """Is this about sending something from the conversation? "Email that to Asha"."""
    return bool(_PASSES_ON.match(message.strip()))


def only_passes_on(message: str) -> bool:
    """Is that all it says? "Email that to Asha and say sorry" wants more than a copy."""
    return passes_on(message) and bool(_ONLY_PASSES_ON.fullmatch(_as_written(message.strip())))


def requested_actions(message: str, ready: Collection[ActionKind]) -> tuple[ActionKind, ...]:
    """What this message asks JARVIS to do, out of what is set up. Usually nothing."""
    return tuple(split_requests(message, ready))


def split_requests(message: str, ready: Collection[ActionKind]) -> dict[ActionKind, str]:
    """Which part of the message is about which action."""
    message = message.strip()
    found: dict[ActionKind, tuple[int, int]] = {}
    for before, start in [(0, 0), *(m.span() for m in _SECOND_REQUEST.finditer(message))]:
        for kind in ready:
            if kind not in found and _asks_for(kind, message[start:]):
                found[kind] = (before, start)
    parts: dict[ActionKind, str] = {}
    for kind, (_, start) in found.items():
        end = min((before for before, later in found.values() if later > start), default=None)
        part = message[start:end]
        # "... and put it in my calendar" only makes sense together with the rest.
        alone = len(found) == 1
        parts[kind] = message if alone or _LEANS_ON_THE_REST.search(part) else part
    return parts


def _asks_for(kind: ActionKind, text: str) -> bool:
    if _PATTERNS[kind].match(text):
        return True
    # With an address in it, "Tell asha@example.com that ..." can only be an email.
    return kind == "email" and bool(_WRITES_TO_AN_ADDRESS.match(text) and find_addresses(text))


def asks_for_change(message: str) -> bool:
    """Is this about the draft that JARVIS just showed? For example "Make it shorter"."""
    message = message.strip()
    return bool(
        len(message) <= MOST_CHARS_OF_A_CHANGE
        and not approves(message)
        and _CHANGES.match(message)
        and _ABOUT_THE_DRAFT.search(message)
    )


def may_correct(message: str) -> bool:
    """Could this be a short correction? Only if it also contains a date, an amount or so."""
    message = message.strip()
    return bool(
        len(message.split()) <= MOST_WORDS_OF_A_CORRECTION
        and not message.endswith("?")
        and _CORRECTS.match(message)
    )


def approves(message: str) -> bool:
    """ "Yes, send it". That is not enough to send anything, because a word can be misheard."""
    words = set(re.findall(r"[^\W\d_]+|\S", re.sub(r"[\s,.!]+", " ", message.casefold())))
    return bool(words & _APPROVING) and words <= _APPROVING | _AROUND_APPROVING


def changes_only_the_address(message: str) -> bool:
    without = _ADDRESS.sub("", _SPOKEN_ADDRESS.sub("", message))
    return bool(find_addresses(message)) and bool(_ONLY_AN_ADDRESS.fullmatch(without))


def find_addresses(text: str) -> list[str]:
    """The email addresses in a text, each one once."""
    return list(dict.fromkeys(_ADDRESS.findall(_as_written(text))))


def _as_written(text: str) -> str:
    return _SPOKEN_ADDRESS.sub(lambda m: f"{m[1]}@{m[2].replace(' dot ', '.')}", text)


# Words of a saved fact that do not say whose address it is.
_NO_NAME = frozenset(
    """
    a an and address at be e email for has her his id is its mail my of our s the their
    to uses work private home can reached you i me know that
    """.split()
)
_RECIPIENT = re.compile(
    rf"\b(?:{_MAIL}|to|tell|ask|inform|invite|let|and)\s+((?:[\w'.-]+\s*){{1,3}})", re.I
)


def find_known_addresses(message: str, facts: Iterable[str]) -> list[str]:
    """ "Email Asha that ..." after "Remember that Asha's email is asha@example.com"."""
    named = {
        word
        for found in _RECIPIENT.findall(message)
        for word in re.findall(r"[^\W\d_]+", found.casefold())
    } - _NO_NAME
    known = []
    for fact in facts:
        words = set(re.findall(r"[^\W\d_]+", _ADDRESS.sub(" ", fact).casefold())) - _NO_NAME
        if named & words:
            known += find_addresses(fact)
    return list(dict.fromkeys(known))


_CURRENCY = r"(?:rs\.?|inr|₹|\$|€|£|usd|eur)"
_CURRENCY_WORD = r"(?:rupees?|rs\.?|inr|dollars?|usd|euros?|eur|pounds?|bucks|/-|₹|€|£|\$)"
_NUMBER = r"(?<!\d)(?<!\d,)(\d[\d,]*(?:\.\d+)?)"
_AMOUNTS = (
    rf"{_CURRENCY}\s*{_NUMBER}",
    rf"{_NUMBER}\s*{_CURRENCY_WORD}",
    rf"\b{_NUMBER} for\b",
    rf"\b(?:spent|paid|costs?)\s+{_NUMBER}",
    rf"(?:\bfor|\bof|[:=])\s*{_NUMBER}(?=\s*(?:$|[.!]|to|in|on))",
)


# "It was 480", but not "It was 480 people" or "It was in 1998".
_ONLY_A_NUMBER = rf"(?<!\bin )(?<!\bat ){_NUMBER}(?=\s*(?:$|[.,;!]|(?:not|instead|please|and)\b))"
_OLD_NUMBER = re.compile(r"\b(?:not|instead of|rather than|from) \d[\d,.]*", re.IGNORECASE)


def find_corrected_amount(text: str) -> str:
    """The amount in "It was 480, not 450". Elsewhere, a number alone could mean anything."""
    text = _OLD_NUMBER.sub("", text)
    if amount := find_amount(text):
        return amount
    alone = re.search(_ONLY_A_NUMBER, text, re.IGNORECASE)
    return alone[1].replace(",", "") if alone and len(re.findall(_NUMBER, text)) == 1 else ""


def find_amount(text: str) -> str:
    """The amount of money in a request, without its currency. Empty if it is not clear."""
    for pattern in _AMOUNTS:
        amounts = {found.replace(",", "") for found in re.findall(pattern, text, re.IGNORECASE)}
        if len(amounts) == 1:
            return amounts.pop()
    return ""
