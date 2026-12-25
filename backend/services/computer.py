"""Carries out commands for this computer, out of a fixed list.

Opening something, the sound, the player and the lock happen at once: they do no harm, and you can
undo them. Sleep, restart and shutdown wait for your button, because JARVIS is gone afterwards.
There is no command that deletes, types, closes a program or runs something you name freely.
"""

import asyncio
import logging
import re
import subprocess
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from types import ModuleType
from urllib.parse import quote_plus

from backend.config.settings import Settings
from backend.errors import InvalidAction
from backend.models.action import Draft
from backend.services.computer_requests import NEEDS_BUTTON, Command, find_commands

logger = logging.getLogger(__name__)

STEP = 10  # Percent, for "louder" and "quieter".
# So that the answer still reaches your phone.
SECONDS_BEFORE_POWER = 5
_LOOK_AGAIN_AFTER_SECONDS = 60  # You may have installed a new program.
_MOST_CHOICES = 4

FOLDERS = {
    "Desktop": "shell:Desktop",
    "Documents": "shell:Personal",
    "Downloads": "shell:Downloads",
    "Music": "shell:My Music",
    "Pictures": "shell:My Pictures",
    "Videos": "shell:My Video",
}
WEBSITES = {
    "Activepieces": "https://cloud.activepieces.com",
    "ChatGPT": "https://chatgpt.com",
    "Claude": "https://claude.ai",
    "Facebook": "https://www.facebook.com",
    "GitHub": "https://github.com",
    "Gmail": "https://mail.google.com",
    "Google": "https://www.google.com",
    "Google Calendar": "https://calendar.google.com",
    "Google Docs": "https://docs.google.com/document",
    "Google Drive": "https://drive.google.com",
    "Google Maps": "https://www.google.com/maps",
    "Google Sheets": "https://docs.google.com/spreadsheets",
    "Google Translate": "https://translate.google.com",
    "Instagram": "https://www.instagram.com",
    "LinkedIn": "https://www.linkedin.com",
    "Netflix": "https://www.netflix.com",
    "Reddit": "https://www.reddit.com",
    "Spotify": "https://open.spotify.com",
    "Stack Overflow": "https://stackoverflow.com",
    "WhatsApp": "https://web.whatsapp.com",
    "Wikipedia": "https://www.wikipedia.org",
    "X": "https://x.com",
    "YouTube": "https://www.youtube.com",
    "YouTube Music": "https://music.youtube.com",
}
# What you search for takes the place of the {}.
SEARCHES = {
    "GitHub": "https://github.com/search?q={}",
    "Google": "https://www.google.com/search?q={}",
    "Google Maps": "https://www.google.com/maps/search/?api=1&query={}",
    "Wikipedia": "https://en.wikipedia.org/w/index.php?search={}",
    "YouTube": "https://www.youtube.com/results?search_query={}",
}
_BROWSER_NAMES = {"chrome": "Chrome", "edge": "Edge", "firefox": "Firefox"}
# How people call them.
_OTHER_NAMES = {
    "browser": "microsoftedge", "calc": "calculator", "calendar": "googlecalendar",
    "chrome": "googlechrome", "cmd": "commandprompt", "drive": "googledrive",
    "edge": "microsoftedge", "email": "gmail", "emails": "gmail", "explorer": "fileexplorer",
    "files": "fileexplorer",
    "images": "pictures", "inbox": "gmail", "mail": "gmail", "mails": "gmail", "maps": "googlemaps",
    "powershell": "windowspowershell", "sheets": "googlesheets",
    "translate": "googletranslate", "translator": "googletranslate", "twitter": "x",
    "vscode": "visualstudiocode", "whatsappweb": "whatsapp",
}  # fmt: skip
_NEVER_OPEN = re.compile(r"uninstall|deinstall|\bremove\b", re.IGNORECASE)


@dataclass(frozen=True)
class Step:
    """A command that JARVIS understood completely, before anything happens."""

    command: Command
    # What to open. Several if the name fits more than one program, and none if it fits nothing.
    places: tuple[tuple[str, str], ...] = ()

    @property
    def needs_button(self) -> bool:
        return self.command.name in NEEDS_BUTTON


class Computer:
    def __init__(self, settings: Settings, system: ModuleType | None = None) -> None:
        """Tests pass a pretend system, so that they never touch the real computer."""
        self._system = system
        if not system and settings.control_computer and sys.platform == "win32":
            from backend.services import windows

            self._system = windows
        self.ready = settings.control_computer and self._system is not None
        self._programs: dict[str, str] = {}
        self._read_at = float("-inf")
        self._reading = asyncio.Lock()
        self._power: asyncio.Task[None] | None = None

    async def understand(self, message: str, about_documents: bool = False) -> tuple[Step, ...]:
        """The commands in this message, or nothing if it is an ordinary message.

        "Open chapter two" is about your document, if you have chosen one.
        """
        if not self.ready:
            return ()
        steps = []
        for command in find_commands(message):
            places: tuple[tuple[str, str], ...] = ()
            if command.name == "open":
                places = await self._find(command)
                if not places and (not command.certain or about_documents):
                    return ()
            if command.name == "search":
                if about_documents and not command.certain:
                    return ()
                site = command.site or "Google"
                places = ((site, SEARCHES[site].format(quote_plus(command.target))),)
            if command.name == "new tab":
                places = (("a new tab", WEBSITES["Google"]),)
            steps.append(Step(command, places))
        return tuple(steps)

    async def run(self, steps: Sequence[Step]) -> str:
        """Do it, and say what happened."""
        return " ".join([await self._do(step) for step in steps if not step.needs_button])

    async def power(self, name: str) -> None:
        """Only ActionService calls this, after you pressed the button."""
        if not self.ready or name not in NEEDS_BUTTON:
            raise InvalidAction("JARVIS cannot do that.")
        if self._power:
            self._power.cancel()
        self._power = asyncio.create_task(self._switch(name))

    def close(self) -> None:
        if self._power:
            self._power.cancel()

    async def _switch(self, name: str) -> None:
        await asyncio.sleep(SECONDS_BEFORE_POWER)
        work = {
            "sleep": self._system.sleep,
            "restart": self._system.restart,
            "shut down": self._system.shut_down,
        }[name]
        logger.info("Computer: %s", name)
        try:
            await asyncio.to_thread(work)
        except (OSError, subprocess.SubprocessError) as error:
            logger.warning("Computer: %s did not work: %s", name, type(error).__name__)

    async def _do(self, step: Step) -> str:
        name = step.command.name
        if name == "open" and len(step.places) != 1:
            return _which_one(step)
        try:
            answer = await asyncio.to_thread(self._work, step)
        except (OSError, subprocess.SubprocessError) as error:
            logger.warning("Computer: %s did not work: %s", name, type(error).__name__)
            if browser := _BROWSER_NAMES.get(step.command.browser):
                return f"I could not open {browser}. Is it installed on your computer?"
            return _FAILED.get(name, "I could not change the sound. Is a speaker connected?")
        # What you open is private: never log it.
        logger.info("Computer: %s", name)
        return answer

    def _work(self, step: Step) -> str:
        system, name = self._system, step.command.name
        if name in ("open", "search", "new tab"):
            [(title, address)] = step.places
            browser = step.command.browser
            system.open_address(address, browser)
            what = f"searching {title} for “{step.command.target}”"
            what = what if name == "search" else f"opening {title}"
            where = f" in {_BROWSER_NAMES[browser]}" if browser else ""
            return f"I am {what}{where} on your computer."
        if name == "lock":
            system.lock()
            return "I am locking your computer. Sign in there to use it again."
        if name in ("play_pause", "next", "previous"):
            system.press(name)
            key = {"play_pause": "play and pause"}.get(name, name)
            return f"I pressed the {key} key on your computer."
        level, _ = system.volume()
        if name in ("mute", "unmute"):
            system.set_muted(name == "mute")
        else:
            level = {
                "louder": min(100, level + STEP),
                "quieter": max(0, level - STEP),
                "volume": int(step.command.target or 0),
            }[name]
            system.set_volume(level)
            if name != "quieter":
                system.set_muted(False)
        level, muted = system.volume()
        if muted:
            return f"The sound of your computer is off now. The volume is {level}%."
        return f"The volume of your computer is {level}% now."

    async def _find(self, command: Command) -> tuple[tuple[str, str], ...]:
        if command.browser:  # "Open YouTube in Chrome". A program does not open in a browser.
            wanted = _key(command.target)
            website = _exactly(_OTHER_NAMES.get(wanted, wanted), WEBSITES)
            return (website,) if website else ()
        wanted = _key(command.target)
        wanted = _OTHER_NAMES.get(wanted, wanted)
        if wanted == "whats":  # "What's App" was understood as an app called "What's".
            wanted = "whatsapp"
        if folder := _exactly(wanted, FOLDERS):
            return (folder,)
        programs = await self._known_programs()
        # An installed program comes before the website with the same name.
        found = _exactly(wanted, programs) or _exactly(wanted, WEBSITES)
        if not found and time.monotonic() - self._read_at > _LOOK_AGAIN_AFTER_SECONDS:
            programs = await self._known_programs(again=True)
            found = _exactly(wanted, programs)
        if found:
            return (found,)
        return () if command.exact else _by_words(command.target, programs)

    async def _known_programs(self, again: bool = False) -> dict[str, str]:
        """Reading the list takes some seconds, so it is kept."""
        async with self._reading:
            if again or not self._programs:
                try:
                    listed = await asyncio.to_thread(self._system.programs)
                    self._programs = {
                        title: address
                        for title, address in listed.items()
                        if not _NEVER_OPEN.search(title)
                    }
                except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
                    logger.warning("Cannot list the programs: %s", type(error).__name__)
                self._read_at = time.monotonic()
        return self._programs


_FAILED = {
    "open": "That did not open. Please try it on the computer itself.",
    "search": "I could not open your browser.",
    "new tab": "I could not open your browser.",
    "lock": "I could not lock your computer.",
    "play_pause": "I could not reach the player on your computer.",
    "next": "I could not reach the player on your computer.",
    "previous": "I could not reach the player on your computer.",
}


def power_draft(steps: Sequence[Step]) -> Draft | None:
    """The card with the button. One is enough: after the first, JARVIS is gone."""
    names = (step.command.name for step in steps if step.needs_button)
    return next((Draft("computer", {"command": name}) for name in names), None)


def _which_one(step: Step) -> str:
    if step.places:
        names = ", ".join(title for title, _ in step.places[:_MOST_CHOICES])
        return f"Several programs fit that name: {names}. Please say the full name."
    return (
        f"I could not find “{step.command.target}” on your computer. I can open programs from the "
        "Start menu, your own folders such as Downloads, and well-known websites."
    )


def _key(name: str) -> str:
    """ "What's App" and "WhatsApp" are the same when you say them."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _exactly(wanted: str, places: dict[str, str]) -> tuple[str, str] | None:
    return next(((title, at) for title, at in places.items() if _key(title) == wanted), None)


def _by_words(target: str, places: dict[str, str]) -> tuple[tuple[str, str], ...]:
    """ "Open Teams" means "Microsoft Teams"."""
    words = set(re.findall(r"[a-z0-9]+", target.lower()))
    if not any(len(word) >= 3 for word in words):
        return ()
    return tuple(
        (title, at)
        for title, at in places.items()
        if words <= set(re.findall(r"[a-z0-9]+", title.lower()))
    )
