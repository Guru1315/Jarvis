"""Recognises commands for this computer, such as "Open YouTube" or "Turn the volume to 50".

These are fixed rules, like those for emails and events. The whole message has to be a command:
"How do I lock my laptop?" is a question, and nothing that stands in a document counts. The model
never decides that something happens on your computer.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import Literal

from backend.services.requests import POLITE

CommandName = Literal[
    "open", "search", "new tab", "louder", "quieter", "volume", "mute", "unmute", "play_pause", "next", "previous",
    "lock", "sleep", "restart", "shut down",
]  # fmt: skip
# You could lose your way back to JARVIS with these, so they wait for your button.
NEEDS_BUTTON: tuple[CommandName, ...] = ("sleep", "restart", "shut down")
MOST_COMMANDS = 5
MOST_CHARS = 200


@dataclass(frozen=True)
class Command:
    name: CommandName
    # What to open or to search for, or how loud in percent.
    target: str = ""
    # "Open Spotify on my laptop" can only mean this computer. "Open question" may be anything.
    certain: bool = False
    # "Start" and "run" are used for many things, so they need the exact name of a program.
    exact: bool = False
    # Where to search, and in which browser. Empty means Google, and your usual browser.
    site: str = ""
    browser: str = ""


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
# "Hey Alexa, ..." Any name will do.
_GREETING = re.compile(r"^(?:hey|hi|hello|yo|ok|okay) [\w']+[,!]+ ", re.IGNORECASE)
_WISH = re.compile(r"(?:i (?:want|wanna|need|would like)(?: to)?|i'd like to|let me) ")
_END = re.compile(
    rf"(?:[\s.,!?]+|\b(?:please|pls|plz|for me|thanks|thank you|bro|buddy|dude|yaar|bhai"
    rf"|(?P<maybe>now|right now|quickly|again|jarvis|da|macha|machan)"
    rf"|(?P<here>(?:on|in) (?:{_COMPUTER}|the browser|my browser))))$"
)
_OPEN = re.compile(
    r"(?P<verb>open up|open|launch|start|run|go to|show me|bring up) "
    r"(?P<what>[^\n,;:!?\"“”]{1,60}?)"
    r"(?P<sort> (?:app|application|program|website|site|page|folder))?"
)
_NOT_A_NAME = re.compile(r"(?:an?|some|any|with|by|from|for|to|up|off|over|again)\b")
_AND = re.compile(
    r"(?:[.,;!] ?|,? )(?:and then|and also|and|then) |[.,;!] "
    # Not in "Solitaire & Casual Games".
    r"| ?& ?(?=(?:open|search|google|play|go|turn|set|mute|lock|pause|find|put|type) )"
)


_IN_BROWSER = re.compile(
    r"(?: (?:in|on) (?:an? |the |my )?(?:new )?(?:tab|window))?"
    r"(?: (?:in|on|with|using) (?:google |microsoft |mozilla )?(?P<browser>chrome|edge|firefox))?$"
)
_BROWSER = re.compile(
    r"(?:(?:google )?(?P<chrome>chrome)|(?:microsoft )?(?P<edge>edge)|(?:mozilla )?"
    r"(?P<firefox>firefox))(?: browser)?|(?P<usual>browser|web browser|internet)"
)
_NEW_TAB = re.compile(
    r"(?:(?:open|open up|launch|start) )?(?:(?:google |microsoft )?(?P<browser>chrome|edge|firefox) )?"
    r"(?:in |with )?(?:an? )?new (?:tab|window)"
)
_ONLY_A_BROWSER = re.compile(
    r"(?:in|on|with|using) (?:google |microsoft )?(?P<browser>chrome|edge|firefox)(?: browser)?"
)
# "Search in Chrome for tea": the browser stands in the middle.
_BROWSER_FIRST = re.compile(
    r"(?P<verb>search) (?:in|on|with|using) (?:google |microsoft )?(?P<browser>chrome|edge|firefox) "
)
# These mean a search only after "Open YouTube and ..." or "Go to Google and ...".
_TYPES = re.compile(r"(?:type|type in|enter|write|look for|find) (?P<what>.+)")
_PLAYS = re.compile(r"(?:play|watch|find|look for) (?P<what>.+)")
_SITES = {
    "google": "Google", "web": "Google", "internet": "Google", "youtube": "YouTube",
    "you tube": "YouTube", "wikipedia": "Wikipedia", "maps": "Google Maps",
    "google maps": "Google Maps", "github": "GitHub",
}  # fmt: skip
_SITE = rf"(?:the )?(?P<site>{'|'.join(sorted(_SITES, key=len, reverse=True))})"
_SEARCHES = tuple(
    re.compile(pattern)
    for pattern in (
        rf"(?:search|look) (?:on |in )?{_SITE} for (?P<what>.+)",
        rf"search (?:on|in) {_SITE} (?P<what>.+)",
        rf"(?:search|google|look)(?: up)?(?: for| about)? (?P<what>.+?) (?:on|in) {_SITE}",
        r"(?:play|watch|find|show me) (?P<what>.+?) on (?P<site>you ?tube)",
        r"(?:find|show me) (?P<what>.+?) (?:on|in) (?P<site>google maps|maps|google|wikipedia)",
        r"search(?: up)?(?: for| about)? (?P<what>.+)",
        r"google(?: for)? (?P<what>.+)",
    )
)
_RESULTS_OF = re.compile(r"^(?:the )?results? (?:of|for|about) ")
# "Search my documents" is not about the web, and "Search engines are ..." is no command.
_NOT_FOR_THE_WEB = re.compile(
    r"(?:my|our|your|this|that|these|those|it|above|engines?|algorithms?|functions?|bar|history|tree|"
    r"(?:the|a|an) (?:documents?|pdfs?|files?|text|list|conversations?|history|memory|table|code)|"
    r"(?:is|was|are|were|has|have|had|can|does|did|and|or|vs|docs|drive|calendar|sheets|translate|"
    r"maps|chrome|pixel|cloud|home|assistant|account)\b)(?:\b|$)"
)


def find_commands(message: str) -> tuple[Command, ...]:
    """The commands in this message, in order. Nothing if any part of it is something else."""
    if len(message) > MOST_CHARS:
        return ()
    message = _GREETING.sub("", message.strip(), count=1)
    several = _AND.search(message.strip(" .,!"))
    if several and (found := _read_parts(_AND.split(message))):
        return found
    # "Search for salt and pepper" is one command after all.
    command = _read(message)
    return (command,) if command and not (several and command.name == "open") else ()


def _read_parts(parts: Iterable[str]) -> tuple[Command, ...]:
    found: list[Command] = []
    for part in parts:
        text, here = _trim(part)
        if not text:
            continue
        command = _read_after(found[-1], part) if found else None
        command = command or _read(part)
        if not command and (only := _ONLY_A_BROWSER.fullmatch(text)):
            command = Command("new tab", certain=True, browser=only["browser"])  # "In Chrome, ..."
        if not command and found and found[-1].name == "open" and not _NOT_A_NAME.match(text):
            command = Command("open", _name(text), here, exact=True)  # "Open YouTube and Gmail"
        if not command:
            return ()
        if found and (joined := _join(found[-1], command, text)):
            found[-1] = joined
        else:
            found.append(command)
    return tuple(found) if len(found) <= MOST_COMMANDS else ()


def _join(first: Command, then: Command, text: str) -> Command | None:
    """ "Open Chrome and search for tea" is a single search, in Chrome."""
    goes_there = then.name in ("search", "new tab") or (
        then.name == "open" and text.startswith("go to ")
    )
    if not goes_there:
        return None
    if first.name == "new tab":
        return replace(then, browser=then.browser or first.browser, certain=True)
    if first.name != "open":
        return None
    if browser := _BROWSER.fullmatch(first.target):
        name = browser.lastgroup or ""
        name = "" if name == "usual" else name
        return replace(then, browser=then.browser or name, certain=True)
    site = _SITES.get(first.target, "")
    if then.name == "search" and site and then.site in ("", site):
        return replace(then, site=site, browser=then.browser or first.browser, certain=True)
    return None


def _read_after(first: Command, part: str) -> Command | None:
    """What only makes sense together with the part before it."""
    text, _ = _trim(part, all_words=False)
    site = _SITES.get(first.target, "") if first.name == "open" else ""
    opened = site or first.name == "new tab" or _BROWSER.fullmatch(first.target)
    if site == "YouTube" and (match := _PLAYS.fullmatch(text)):
        return Command("search", match["what"], certain=True, site=site)
    if opened and (match := _TYPES.fullmatch(text)):
        return Command("search", match["what"], certain=True)
    return None


def _read_search(text: str, browser: str) -> Command | None:
    if first := _BROWSER_FIRST.match(text):
        browser = first["browser"]
        text = f"{first['verb']} {text[first.end() :]}"
    for pattern in _SEARCHES:
        if match := pattern.fullmatch(text):
            what = _RESULTS_OF.sub("", match["what"]).strip(" '\"“”")
            site = match.groupdict().get("site")
            if not what or (not site and _NOT_FOR_THE_WEB.match(what)):
                return None
            place = _SITES[site] if site else ""
            return Command("search", what, bool(place or browser), site=place, browser=browser)
    return None


def _read(message: str) -> Command | None:
    text, here = _trim(message)
    if wish := _WISH.match(text):  # "I want to play" may be about chess, so only clear ones count.
        command = _read(text[wish.end() :])
        clear = command and command.certain and command.name in ("open", "search", "new tab")
        return command if clear else None
    for name, pattern in _PATTERNS:
        if match := pattern.fullmatch(text):
            level = _percent(match["level"]) if name == "volume" else None
            if name == "volume" and level is None:
                return None
            return Command(name, "" if level is None else str(level), certain=True)
    place = _IN_BROWSER.search(text)
    browser = (place and place["browser"]) or ""
    inside = text[: place.start()] if place else text
    if tab := _NEW_TAB.fullmatch(inside):
        return Command("new tab", certain=True, browser=browser or tab["browser"] or "")
    # "Search for JARVIS" is not "Search for", so fewer words are left out.
    words, _ = _trim(message, all_words=False)
    place = _IN_BROWSER.search(words)
    if search := _read_search(words[: place.start()] if place else words, browser):
        return search
    match = _OPEN.fullmatch(inside)
    if not match or _NOT_A_NAME.match(match["what"]):
        return None
    what = _name(match["what"])
    calls_it = match["verb"] in ("open", "open up", "launch")
    short = len(what.split()) <= 2 and what == match["what"] and not re.search(r"\d", what)
    certain = here or bool(match["sort"]) or (calls_it and short)
    return Command("open", what, certain, not calls_it, browser=browser) if what else None


def _name(text: str) -> str:
    text = re.sub(r"^(?:(?:the|my|your) )+", "", text).strip()
    text = re.sub(
        r"^((?:google |microsoft |mozilla )?(?:chrome|edge|firefox)) browser$", r"\1", text
    )
    return re.sub(r"^(?:www\.)?([a-z]+)\.(?:com|org|net|in|ai)$", r"\1", text)  # "youtube.com"


def _trim(message: str, all_words: bool = True) -> tuple[str, bool]:
    """Without "Hey bro, could you" and "on my laptop, please". True if it named the computer.

    Some words at the end can also belong to what you search for, such as "now" or "JARVIS".
    """
    text = " ".join(message.lower().replace("’", "'").split())
    text = f"{text} "
    text = text[_POLITE_START.match(text).end() :]
    here = False
    while match := _END.search(text):
        if match["maybe"] and not all_words:
            break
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
