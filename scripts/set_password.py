"""Set, change or remove the password of JARVIS. It also works while JARVIS is running.

    python scripts/set_password.py
    python scripts/set_password.py --remove

A new password signs out every device. Forgot it? Just set a new one.
"""

import getpass
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.config.settings import Settings  # noqa: E402
from backend.database.access_store import AccessStore  # noqa: E402
from backend.database.database import Database  # noqa: E402
from backend.errors import StorageFailed  # noqa: E402
from backend.services.access import (  # noqa: E402
    MAX_PASSWORD_CHARS,
    MIN_PASSWORD_CHARS,
    hash_password,
)

TRIES = 3


def invent() -> str:
    """For example "kadu-remi-topa-nisu-vole": easy to type on a phone, and about 63 bits strong."""
    syllables = [c + v for c in "bdfghjklmnprstvz" for v in "aeiou"]
    return "-".join(secrets.choice(syllables) + secrets.choice(syllables) for _ in range(5))


def problem_with(password: str) -> str | None:
    if len(password) < MIN_PASSWORD_CHARS:
        return f"Use at least {MIN_PASSWORD_CHARS} characters. Four or five random words work well."
    if len(password) > MAX_PASSWORD_CHARS:
        return f"Use at most {MAX_PASSWORD_CHARS} characters."
    if len(set(password.lower())) < 5:
        return "That is too easy to guess."
    return None


def ask() -> str:
    if not sys.stdin.isatty():  # For scripts: the password is the first line of the input.
        password = sys.stdin.readline().rstrip("\r\n")
        if problem := problem_with(password):
            sys.exit(problem)
        return password
    print("Choose a password for JARVIS. You will not see it while you type.")
    print("Or press Enter, and JARVIS invents one for you.\n")
    for _ in range(TRIES):
        password = getpass.getpass("Password: ")
        if not password:
            password = invent()
            print(f"\nYour password is:  {password}\n\nWrite it down now. It is not shown again.")
            return password
        if problem := problem_with(password):
            print(f"{problem}\n")
        elif getpass.getpass("Once more: ") != password:
            print("These two were not the same.\n")
        else:
            return password
    sys.exit("Nothing was changed.")


def main() -> None:
    settings = Settings()
    try:
        database = Database(settings.database)
        store = AccessStore(database)
        if sys.argv[1:] == ["--remove"]:
            if settings.reachable_from_outside:
                sys.exit("JARVIS needs a password, because other devices can reach it.")
            store.remove_password()
            print("JARVIS has no password any more.")
        elif sys.argv[1:]:
            sys.exit(__doc__)
        else:
            store.save_password(hash_password(ask()))
            print("\nSaved. Every device has to sign in now, this computer too.")
        database.close()
    except StorageFailed as error:
        sys.exit(f"{error.message}\n{error.hint}")
    except KeyboardInterrupt:
        sys.exit("\nNothing was changed.")


if __name__ == "__main__":
    main()
