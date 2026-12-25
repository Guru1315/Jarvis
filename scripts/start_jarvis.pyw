"""Start JARVIS without a terminal window, and open it like an app. Made for Windows.

    .venv\\Scripts\\pythonw scripts\\start_jarvis.pyw            start it and open its window
    .venv\\Scripts\\pythonw scripts\\start_jarvis.pyw --quiet    only start it
    .venv\\Scripts\\pythonw scripts\\start_jarvis.pyw --stop     stop it

If JARVIS is already running, the first one only opens the window.
"""

import ctypes
import json
import subprocess
import sys
import time
import urllib.request
import webbrowser
import winreg
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

START_WITHIN_SECONDS = 40  # Right after Windows starts, everything is slow.
STOP_WITHIN_SECONDS = 15
# These browsers can show a page in a window of its own, without tabs and an address bar.
APP_BROWSERS = {"ChromeHTML": "chrome.exe", "MSEdgeHTM": "msedge.exe"}


def is_running(address: str) -> bool:
    """Raises RuntimeError if another program answers at this address."""
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with direct.open(f"{address}/health", timeout=2) as response:
            if json.load(response).get("service") == "JARVIS":
                return True
    except (ConnectionError, TimeoutError, urllib.error.URLError) as error:
        if not isinstance(error, urllib.error.HTTPError):
            return False
    except ValueError:
        pass
    raise RuntimeError(f"Another program already uses {address}.\n\nSet JARVIS_PORT in .env.")


def start(address: str, log_file: Path) -> None:
    server = subprocess.Popen(
        [Path(sys.executable).with_name("pythonw.exe"), "-m", "backend"],
        cwd=ROOT,
        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    until = time.monotonic() + START_WITHIN_SECONDS
    while time.monotonic() < until:
        if is_running(address):
            return
        if server.poll() is not None:
            raise RuntimeError(f"JARVIS stopped right after it started.\n\n{_last_problem(log_file)}")
        time.sleep(0.2)
    raise RuntimeError(f"JARVIS does not answer.\n\n{_last_problem(log_file)}")


def _last_problem(log_file: Path) -> str:
    try:
        lines = log_file.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    problems = [line.split(": ", 1)[-1] for line in lines[-50:] if " ERROR " in line]
    where = "To see more, start it in a terminal: .venv\\Scripts\\python -m backend"
    return f"{problems[-1]}\n\n{where}" if problems else where


def stop(address: str, stop_file: Path) -> None:
    if not is_running(address):
        return
    stop_file.touch()
    until = time.monotonic() + STOP_WITHIN_SECONDS
    while is_running(address):
        if time.monotonic() > until:
            raise RuntimeError("JARVIS does not stop. Restart the computer, or end it by hand.")
        time.sleep(0.2)


def open_window(address: str) -> None:
    """In your usual browser, where you are already signed in and gave access to the microphone."""
    if browser := _usual_browser():
        subprocess.Popen([browser, f"--app={address}"])
    else:
        webbrowser.open(address)


def _usual_browser() -> str | None:
    choice = r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice"
    paths = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, choice) as key:
            kind = winreg.QueryValueEx(key, "ProgId")[0]
    except OSError:
        return None
    program = next((exe for name, exe in APP_BROWSERS.items() if kind.startswith(name)), None)
    for place in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE) if program else ():
        try:
            with winreg.OpenKey(place, rf"{paths}\{program}") as key:
                return winreg.QueryValueEx(key, None)[0].strip('"')
        except OSError:
            continue
    return None


def main() -> None:
    from backend.config.settings import Settings  # Here, so that its errors are shown as well.

    settings = Settings()
    address = f"http://127.0.0.1:{settings.port}"
    if "--stop" in sys.argv:
        stop(address, settings.stop_file)
        return
    if not is_running(address):
        start(address, settings.log_file)
    if "--quiet" not in sys.argv:
        open_window(address)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:  # There is no terminal to show it in.
        if sys.stderr:
            sys.exit(str(error))
        ctypes.windll.user32.MessageBoxW(None, str(error), "JARVIS", 0x10)
        sys.exit(1)
