"""Who may use JARVIS: one password, and the devices that signed in with it.

A device that signs in gets a key: a long random text, which its browser sends with every
request. The database holds neither the password nor the keys, only their hashes. A hash is
calculated from the original but cannot be turned back into it, so a stolen copy of the
database lets nobody in.
"""

import asyncio
import hashlib
import hmac
import logging
import secrets
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from backend.config.settings import Settings
from backend.database.access_store import AccessStore, Device
from backend.errors import (
    DeviceNotFound,
    LoginNeeded,
    PasswordNeeded,
    TooManyAttempts,
    WrongPassword,
)

logger = logging.getLogger(__name__)

# From the current guidelines (NIST SP 800-63B): longer beats complicated.
MIN_PASSWORD_CHARS = 15
MAX_PASSWORD_CHARS = 200
# scrypt is slow and needs 64 MB for each try on purpose. You do not notice it, but somebody
# who wants to try millions of passwords does. Strength as recommended by OWASP.
SCRYPT_COST = 2**16

SIGNED_OUT_AFTER = timedelta(days=30)  # Without any use.
_NOTE_USE_EVERY = timedelta(hours=1)  # Writing it down with each request would wear the disk.

_FREE_TRIES = 5
_FIRST_WAIT_SECONDS = 30
_LONGEST_WAIT_SECONDS = 15 * 60


def hash_password(password: str, cost: int = SCRYPT_COST) -> str:
    """The strength and a random salt are part of the result, so it can be raised later."""
    salt = secrets.token_bytes(16)
    return f"scrypt${cost}$8$2${salt.hex()}${_scrypt(password, salt, cost, 8, 2).hex()}"


def password_matches(password: str, saved: str) -> bool:
    _, cost, block, parallel, salt, expected = saved.split("$")
    found = _scrypt(password, bytes.fromhex(salt), int(cost), int(block), int(parallel))
    return hmac.compare_digest(found, bytes.fromhex(expected))


def _scrypt(password: str, salt: bytes, cost: int, block: int, parallel: int) -> bytes:
    memory = 128 * cost * block * 2
    return hashlib.scrypt(
        password.encode(), salt=salt, n=cost, r=block, p=parallel, maxmem=memory, dklen=32
    )


def _hash_key(key: str) -> str:
    # A quick hash is enough here: nobody can guess a random key of 256 bits.
    return hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()


class Access:
    def __init__(
        self,
        settings: Settings,
        store: AccessStore,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._reachable_from_outside = settings.reachable_from_outside
        self._store = store
        self._now = now
        self._clock = clock
        self._one_at_a_time = asyncio.Lock()
        self._wrong = 0
        self._closed_until = 0.0

    @property
    def password_set(self) -> bool:
        return self._store.password_hash() is not None

    def device_with(self, key: str | None) -> Device | None:
        """The device that this key belongs to, if it is still signed in."""
        device = self._store.find_device(_hash_key(key)) if key else None
        if not device:
            return None
        now = self._now()
        unused = now - device.last_used_at
        if unused > SIGNED_OUT_AFTER:
            self._store.remove_device(device.id)
            return None
        if unused > _NOTE_USE_EVERY:
            self._store.mark_used(device.id, now)
        return device

    def check(self, key: str | None, from_outside: bool) -> None:
        """Raises an error unless the sender of this key may use JARVIS."""
        if self.password_set:
            if not self.device_with(key):
                raise LoginNeeded("Please sign in.")
        elif from_outside or self._reachable_from_outside:
            raise PasswordNeeded(
                "JARVIS needs a password before another device may use it.",
                'The README explains how to set one, under "Set a password".',
            )

    async def sign_in(self, password: str, device_name: str) -> str:
        """Returns the key for this device. It is shown only this once."""
        async with self._one_at_a_time:  # So that many tries at once cannot fill the memory.
            wait = self._closed_until - self._clock()
            if wait > 0:
                raise TooManyAttempts(
                    f"Too many wrong passwords. Try again in {_in_words(wait)}.",
                    "Devices that are already signed in still work.",
                )
            saved = self._store.password_hash()
            if saved is None:
                raise PasswordNeeded(
                    "JARVIS has no password yet, so there is nothing to sign in to."
                )
            if not await asyncio.to_thread(password_matches, password, saved):
                self._count_wrong_password()
                raise WrongPassword("That is not the password.")
            self._wrong = 0
            now = self._now()
            self._store.remove_unused(now - SIGNED_OUT_AFTER)
            key = secrets.token_urlsafe(32)
            self._store.add_device(_hash_key(key), device_name, now)
            logger.info("Signed in: %s", device_name)
            return key

    def _count_wrong_password(self) -> None:
        self._wrong += 1
        logger.warning("A wrong password was entered (%d in a row)", self._wrong)
        extra = self._wrong - _FREE_TRIES
        if extra >= 0:
            wait = min(_FIRST_WAIT_SECONDS * 2 ** min(extra, 10), _LONGEST_WAIT_SECONDS)
            self._closed_until = self._clock() + wait
            logger.warning("Nobody can sign in for the next %d seconds", wait)

    def devices(self) -> list[Device]:
        limit = self._now() - SIGNED_OUT_AFTER
        return [device for device in self._store.devices() if device.last_used_at >= limit]

    def sign_out(self, device_id: int) -> None:
        if not self._store.remove_device(device_id):
            raise DeviceNotFound("This device is not signed in any more.")
        logger.info("Signed out a device")


def _in_words(seconds: float) -> str:
    if seconds <= 60:
        return f"{max(1, round(seconds))} seconds"
    minutes = round(seconds / 60)
    return f"{minutes} minute{'s' if minutes > 1 else ''}"


_BROWSERS = (
    ("Edg", "Edge"), ("OPR/", "Opera"), ("SamsungBrowser", "Samsung Internet"),
    ("Firefox/", "Firefox"), ("FxiOS", "Firefox"), ("CriOS", "Chrome"), ("Chrome/", "Chrome"),
    ("Safari/", "Safari"), ("python-httpx2", "The terminal chat"),
)  # fmt: skip
_SYSTEMS = (
    ("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Windows", "Windows"),
    ("Mac OS X", "Mac"), ("Linux", "Linux"),
)  # fmt: skip


def name_device(user_agent: str) -> str:
    """For example "Chrome on Android". It only helps you to recognise your own devices."""
    browser = next((name for sign, name in _BROWSERS if sign in user_agent), "Unknown browser")
    system = next((name for sign, name in _SYSTEMS if sign in user_agent), "")
    return f"{browser} on {system}" if system else browser
