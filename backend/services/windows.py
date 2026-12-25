"""The few things that JARVIS can do on a Windows computer.

Each function does one fixed thing. None of them passes on what you wrote: names are looked up in
a list first, and nothing goes through a command line. Only services/computer.py uses this file.
"""

import ctypes
import json
import os
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from ctypes import POINTER, byref, c_float, c_int, c_ubyte, c_ushort, c_void_p
from ctypes import c_long as HRESULT
from ctypes import c_ulong as DWORD
from pathlib import Path

NO_WINDOW = 0x08000000
_SYSTEM = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32"

# The keys that many keyboards have for this. Windows passes them on to the player in use.
_KEYS = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1}
_KEY_UP = 0x0002

_TO_ALL_WINDOWS = 0xFFFF
_WM_SYSCOMMAND = 0x0112
_SC_MONITORPOWER = 0xF170
_DISPLAY_OFF = 2

_LIST_PROGRAMS = (
    "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
    "ConvertTo-Json -Compress @(Get-StartApps | Select-Object Name, AppID)"
)


_BROWSERS = {"chrome": "chrome.exe", "edge": "msedge.exe", "firefox": "firefox.exe"}


def open_address(address: str, browser: str = "") -> None:
    """A website, a folder or a program from the list. Raises OSError if Windows cannot."""
    if browser:
        # Windows finds the browser by its name. The address is encoded, so it stays one address.
        os.startfile(_BROWSERS[browser], "open", address)
    else:
        os.startfile(address)


def programs() -> dict[str, str]:
    """The programs in the Start menu: their names, and the addresses that open them."""
    listed = subprocess.run(
        [_SYSTEM / "WindowsPowerShell/v1.0/powershell.exe", "-NoProfile", "-NonInteractive"]
        + ["-Command", _LIST_PROGRAMS],
        capture_output=True,
        timeout=30,
        check=True,
        creationflags=NO_WINDOW,
    )
    return {
        program["Name"]: f"shell:AppsFolder\\{program['AppID']}"
        for program in json.loads(listed.stdout.decode("utf-8", "replace"))
    }


def press(key: str) -> None:
    code = _KEYS[key]
    ctypes.windll.user32.keybd_event(code, 0, 0, 0)
    ctypes.windll.user32.keybd_event(code, 0, _KEY_UP, 0)


def lock() -> None:
    if not ctypes.windll.user32.LockWorkStation():
        raise ctypes.WinError()


def sleep() -> None:
    """Many laptops fall asleep when their display goes off ("Modern Standby"). Others are told."""
    if _has_classic_sleep():
        if not ctypes.windll.powrprof.SetSuspendState(False, False, False):
            raise ctypes.WinError()
    else:
        ctypes.windll.user32.PostMessageW(
            _TO_ALL_WINDOWS, _WM_SYSCOMMAND, _SC_MONITORPOWER, _DISPLAY_OFF
        )


def restart() -> None:
    _shutdown("/r")


def shut_down() -> None:
    _shutdown("/s")


def _shutdown(what: str) -> None:
    # With any waiting time above 0, Windows closes all programs by force, and unsaved work is
    # lost. With 0 it asks about it, as in the Start menu.
    subprocess.run([_SYSTEM / "shutdown.exe", what, "/t", "0"], check=True, creationflags=NO_WINDOW)


def _has_classic_sleep() -> bool:
    capabilities = (c_ubyte * 128)()  # More than the structure needs.
    ctypes.windll.powrprof.GetPwrCapabilities(byref(capabilities))
    return bool(capabilities[5])  # SystemS3


# --- The volume, through the audio interface of Windows ---------------------------------------


class _GUID(ctypes.Structure):
    _fields_ = [("a", DWORD), ("b", c_ushort), ("c", c_ushort), ("d", c_ubyte * 8)]

    def __init__(self, text: str) -> None:
        super().__init__()
        ctypes.oledll.ole32.CLSIDFromString(text, byref(self))


_DEVICES = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"  # CLSID_MMDeviceEnumerator
_IDEVICES = "{A95664D2-9614-4F35-A746-DE8DB63617E6}"  # IMMDeviceEnumerator
_IVOLUME = "{5CDF2C82-841E-4546-9722-0CF74078229A}"  # IAudioEndpointVolume
_ANYWHERE = 23  # CLSCTX_ALL
_SPEAKERS, _MULTIMEDIA = 0, 1
# The places of the functions in the tables of these two interfaces.
_RELEASE, _DEFAULT_DEVICE, _ACTIVATE = 2, 4, 3
_SET_LEVEL, _GET_LEVEL, _SET_MUTE, _GET_MUTE = 7, 9, 14, 15


def _call(thing: c_void_p, place: int, types: tuple, *values: object) -> None:
    """Call one function of a COM object. Raises OSError if it fails."""
    table = ctypes.cast(thing, POINTER(POINTER(c_void_p))).contents
    function = ctypes.WINFUNCTYPE(HRESULT, c_void_p, *types)(table[place])
    if (result := function(thing, *values)) < 0:
        raise ctypes.WinError(result)


@contextmanager
def _speakers() -> Iterator[c_void_p]:
    ole32 = ctypes.oledll.ole32
    started = ctypes.windll.ole32.CoInitializeEx(None, 0) >= 0
    held: list[c_void_p] = []
    try:
        devices, device, volume = c_void_p(), c_void_p(), c_void_p()
        ole32.CoCreateInstance(
            byref(_GUID(_DEVICES)), None, _ANYWHERE, byref(_GUID(_IDEVICES)), byref(devices)
        )
        held.append(devices)
        _call(
            devices, _DEFAULT_DEVICE, (c_int, c_int, c_void_p),
            _SPEAKERS, _MULTIMEDIA, ctypes.addressof(device),
        )  # fmt: skip
        held.append(device)
        wanted = _GUID(_IVOLUME)
        _call(
            device, _ACTIVATE, (c_void_p, DWORD, c_void_p, c_void_p),
            ctypes.addressof(wanted), _ANYWHERE, None, ctypes.addressof(volume),
        )  # fmt: skip
        held.append(volume)
        yield volume
    finally:
        for thing in reversed(held):
            release = ctypes.cast(thing, POINTER(POINTER(c_void_p))).contents[_RELEASE]
            ctypes.WINFUNCTYPE(DWORD, c_void_p)(release)(thing)
        if started:
            ctypes.windll.ole32.CoUninitialize()


def volume() -> tuple[int, bool]:
    """How loud it is in percent, and whether the sound is off."""
    level, muted = c_float(), c_int()
    with _speakers() as speakers:
        _call(speakers, _GET_LEVEL, (c_void_p,), ctypes.addressof(level))
        _call(speakers, _GET_MUTE, (c_void_p,), ctypes.addressof(muted))
    return round(level.value * 100), bool(muted.value)


def set_volume(percent: int) -> None:
    with _speakers() as speakers:
        _call(speakers, _SET_LEVEL, (c_float, c_void_p), percent / 100, None)


def set_muted(muted: bool) -> None:
    with _speakers() as speakers:
        _call(speakers, _SET_MUTE, (c_int, c_void_p), int(muted), None)
