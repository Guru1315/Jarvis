"""Make the secret that JARVIS and your flows in Activepieces share, and copy it.

    python scripts/make_secret.py          make it, or copy the one you already have
    python scripts/make_secret.py --new    replace it. Then enter it in all your flows again

It is saved in .env and copied to the clipboard, so that you can paste it into your flows.
It is never shown.
"""

import re
import secrets
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.config.settings import MIN_SECRET_CHARS, PROJECT_ROOT  # noqa: E402

LINE = re.compile(r"^(?:#[ \t]*)?JARVIS_WEBHOOK_SECRET=(.*)$", re.MULTILINE)
CLIPBOARDS = {"win32": "clip", "darwin": "pbcopy"}


def save(file: Path, new: bool = False) -> tuple[str, bool]:
    """Returns the secret, and whether it was made just now."""
    text = file.read_text(encoding="utf-8") if file.exists() else ""
    found = LINE.search(text)
    saved = found[1].strip().strip("\"'") if found and not found[0].startswith("#") else ""
    if len(saved) >= MIN_SECRET_CHARS and not new:
        return saved, False
    secret = secrets.token_hex(32)
    line = f"JARVIS_WEBHOOK_SECRET={secret}"
    if found:
        text = text[: found.start()] + line + text[found.end() :]
    else:
        text = f"{text.rstrip()}\n{line}\n".lstrip()
    file.write_text(text, encoding="utf-8", newline="\n")
    return secret, True


def copy(secret: str) -> bool:
    program = CLIPBOARDS.get(sys.platform)
    if not program:
        return False
    try:
        subprocess.run([program], input=secret.encode("ascii"), check=True)
    except (OSError, subprocess.CalledProcessError):
        return False
    return True


def main() -> None:
    if sys.argv[1:] not in ([], ["--new"]):
        sys.exit(__doc__)
    file = PROJECT_ROOT / ".env"
    secret, made = save(file, new=bool(sys.argv[1:]))
    print("Made a new secret and saved it in .env." if made else "You already have a secret.")
    if copy(secret):
        print("It is copied. Now paste it into the first step of each JARVIS flow in Activepieces.")
    else:
        print("Copy it from .env into the first step of each JARVIS flow in Activepieces.")


if __name__ == "__main__":
    main()
