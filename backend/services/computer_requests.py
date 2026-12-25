"""Recognises commands for this computer, such as "Open YouTube" or "Turn the volume to 50".

These are fixed rules, like those for emails and events. The whole message has to be a command:
"How do I lock my laptop?" is a question, and nothing that stands in a document counts. The model
never decides that something happens on your computer.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from backend.services.requests import POLITE

CommandName = Literal[
    "open", "louder", "quieter", "volume", "mute", "unmute", "play_pause", "next", "previous",
    "lock", "sleep", "restart", "shut down",
]  # fmt: skip
# You could lose your way back to JARVIS with these, so they wait for your button.
NEEDS_BUTTON: tuple[CommandName, ...] = ("sleep", "restart", "shut down")
MOST_COMMANDS = 5
MOST_CHARS = 200


@dataclass(frozen=True)
class Command:
    name: CommandName
    # What to open, or how loud in percent.
    target: str = ""
    # "Open Spotify on my laptop" can only mean this computer. "Open question" may be anything.
    certain: bool = False
    # "Start" and "run" are used for many things, so they need the exact name of a program.
    exact: bool = False


_COMPUTER = r"(?:(?:my|the|this|your) )?(?:laptop|computer|pc|notebook|machine|desktop)"
_SCREEN = rf"(?:{_COMPUTER}|(?:(?:my|the|this) )?screen|windows)"
_SOUND = r"(?:(?:the|my) )?(?:volume|sound|audio)"
_MUSIC = r"(?:(?:the|my|this) )?(?:music|songs?|tracks?|videos?|playback|movie|film|podcast)"
_LOUD = rf"(?:it|{_SOUND}|{_MUSIC})"
_BIT = r"(?: a (?:little )?(?:bit|little|lot))?"
_TRACK = r"(?:song|track|video|episode)"

_UNITS = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen \
fifteen sixteen seventeen eighteen nineteen".split()  # noqa: SIM905
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()  # noqa: SIM905
_NUMBER_WORDS = (
    {word: number for number, word in enumerate(_UNITS)}
    | {word: 20 + 10 * number for number, word in enumerate(_TENS)}
    | {"half": 50, "full": 100, "max": 100, "maximum": 100, "hundred": 100}
)
_WORD = "|".join(_NUMBER_WORDS)
_LEVEL = rf"(?P<level>\d{{1,3}}|(?:(?:the|a|one) )?(?:{_WORD})(?:[ -](?:{_WORD}))?)"

_RULES: tuple[tuple[CommandName, str], ...] = (
    ("louder", rf"(?:make {_LOUD} )?(?:a (?:bit|little) )?louder"),
    ("louder", rf"turn (?:{_LOUD} up{_BIT}|up {_LOUD}{_BIT})"),
    ("louder", rf"(?:(?:increase|raise) {_SOUND}|{_SOUND} up){_BIT}"),
    ("quieter", rf"(?:make {_LOUD} )?(?:a (?:bit|little) )?(?:quieter|softer)"),
    ("quieter", rf"turn (?:{_LOUD} down{_BIT}|down {_LOUD}{_BIT})"),
    ("quieter", rf"(?:(?:decrease|reduce|lower) {_SOUND}|{_SOUND} down){_BIT}"),
    (
        "volume",
        rf"(?:(?:set|put|turn|change|increase|raise|decrease|reduce|lower) )?{_SOUND}"
        rf"(?: level)?(?: up| down)?(?: to| at)? {_LEVEL}(?: ?%| ?per ?cent)?(?: volume)?",
    ),
    ("volume", rf"(?:set to |turn to )?{_LEVEL}(?: ?%| ?per ?cent)? volume"),
    ("mute", rf"(?:mute|silence)(?: (?:it|{_SOUND}|{_MUSIC}|{_COMPUTER}))?"),
    ("mute", rf"(?:turn|switch) (?:off {_SOUND}|{_SOUND} off)|{_SOUND} off"),
    ("unmute", rf"unmute(?: (?:it|{_SOUND}|{_MUSIC}|{_COMPUTER}))?"),
    ("unmute", rf"(?:turn|switch) (?:on {_SOUND}|{_SOUND} (?:back )?on)|{_SOUND} (?:back )?on"),
    ("play_pause", rf"(?:pause|unpause|resume|play)(?: (?:it|{_MUSIC}))?|stop {_MUSIC}"),
    ("play_pause", rf"(?:turn|switch) (?:off {_MUSIC}|{_MUSIC} off)"),
    ("next", rf"(?:(?:play|skip to|go to) )?(?:the )?next {_TRACK}"),
    ("next", rf"skip(?: (?:this|the|that))? {_TRACK}"),
    ("previous", rf"(?:(?:play|go back to|go to) )?(?:the )?(?:previous|last) {_TRACK}"),
    ("lock", rf"lock {_SCREEN}"),
    ("sleep", rf"(?:put|send) (?:{_COMPUTER}|it) (?:to|into) sleep|sleep {_COMPUTER}"),
    ("restart", rf"(?:restart|reboot) {_COMPUTER}"),
    ("shut down", rf"(?:shut ?down|(?:power|switch|turn) off|power down) {_COMPUTER}"),
    ("shut down", rf"(?:shut|power) {_COMPUTER} down|(?:power|switch|turn) {_COMPUTER} off"),
)
_PATTERNS = tuple((name, re.compile(rule)) for name, rule in _RULES)

_POLITE_START = re.compile(POLITE, re.IGNORECASE)
_END = re.compile(
    rf"(?:[\s.,!?]+|\b(?:please|now|for me|thanks|thank you|right now|again|jarvis"
    rf"|(?P<here>(?:on|in) (?:{_COMPUTER}|the browser|my browser))))$"
)
_OPEN = re.compile(
    r"(?P<verb>open up|open|launch|start|run|go to|show me|bring up) "
    r"(?P<what>[^\n,;:!?\"“”]{1,60}?)"
    r"(?P<sort> (?:app|application|program|website|site|page|folder))?"
)
_NOT_A_NAME = re.compile(r"(?:an?|some|any|with|by|from|for|to|up|off|over|again)\b")
_AND = re.compile(r"(?:[.,;!] ?|,? )(?:and then|and also|and|then) |[.,;!] ")


def find_commands(message: str) -> tuple[Command, ...]:
    """The commands in this message, in order. Nothing if any part of it is something else."""
    if len(message) > MOST_CHARS:
        return ()
    if command := _read(message):  # First as a whole: the name of a program can contain "and".
        if command.name != "open" or not _AND.search(message.strip(" .,!")):
            return (command,)
    return _read_parts(_AND.split(message))


def _read_parts(parts: Iterable[str]) -> tuple[Command, ...]:
    found: list[Command] = []
    for part in parts:
        text, here = _trim(part)
        if not text:
            continue
        command = _read(part)
        if not command and found and found[-1].name == "open" and not _NOT_A_NAME.match(text):
            command = Command("open", _name(text), here, exact=True)  # "Open YouTube and Gmail"
        if not command:
            return ()
        found.append(command)
    return tuple(found) if len(found) <= MOST_COMMANDS else ()


def _read(message: str) -> Command | None:
    text, here = _trim(message)
    for name, pattern in _PATTERNS:
        if match := pattern.fullmatch(text):
            level = _percent(match["level"]) if name == "volume" else None
            if name == "volume" and level is None:
                return None
            return Command(name, "" if level is None else str(level), certain=True)
    match = _OPEN.fullmatch(text)
    if not match or _NOT_A_NAME.match(match["what"]):
        return None
    what = _name(match["what"])
    calls_it = match["verb"] in ("open", "open up", "launch")
    short = len(what.split()) <= 2 and what == match["what"] and not re.search(r"\d", what)
    certain = here or bool(match["sort"]) or (calls_it and short)
    return Command("open", what, certain, exact=not calls_it) if what else None


def _name(text: str) -> str:
    return re.sub(r"^(?:(?:the|my|your) )+", "", text).strip()


def _trim(message: str) -> tuple[str, bool]:
    """Without "Hey JARVIS, could you" and "on my laptop, please". True if it named the computer."""
    text = " ".join(message.lower().replace("’", "'").split())
    text = f"{text} "[_POLITE_START.match(f"{text} ").end() :]
    here = False
    while match := _END.search(text):
        here = here or bool(match["here"])
        text = text[: match.start()]
    return text.strip(), here


def _percent(words: str) -> int | None:
    if words.isdecimal():
        return int(words) if int(words) <= 100 else None
    numbers = [_NUMBER_WORDS[word] for word in re.split(r"[ -]", words) if word in _NUMBER_WORDS]
    if "hundred" in words:
        return 100
    if len(numbers) == 2:  # "Forty five", but not "five forty".
        return sum(numbers) if numbers[0] in range(20, 100, 10) and 0 < numbers[1] < 10 else None
    return numbers[0]
