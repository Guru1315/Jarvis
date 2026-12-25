"""Start the server with: python -m backend"""

import logging
import sys
import threading
import time

import uvicorn

from backend.config.logs import set_up_logs
from backend.config.settings import Settings
from backend.database.access_store import AccessStore
from backend.database.database import Database
from backend.errors import StorageFailed
from backend.main import create_app

logger = logging.getLogger("backend")

LOOK_FOR_STOP_EVERY_SECONDS = 1


def main() -> None:
    settings = Settings()
    # A clear message now beats a long error later.
    try:
        database = Database(settings.database)
    except StorageFailed as error:
        sys.exit(f"{error.message}\n{error.hint}")
    password_set = AccessStore(database).password_hash() is not None
    database.close()
    set_up_logs(settings)
    if settings.reachable_from_outside and not password_set:
        logger.error(
            "JARVIS did not start: other devices could reach it, but there is no password. "
            "Set one with scripts/set_password.py."
        )
        sys.exit(1)

    server = uvicorn.Server(
        uvicorn.Config(
            create_app(settings),
            host=settings.host,
            port=settings.port,
            log_config=None,  # backend/config/logs.py takes care of it.
            access_log=False,  # The addresses contain what you search for.
            server_header=False,
            proxy_headers=False,  # JARVIS decides nothing by them, so they cannot fool it.
            # Longer than Tailscale keeps an unused connection (90 seconds). If JARVIS closed it
            # first, a request that is just on its way would be lost.
            timeout_keep_alive=120,
            # After Ctrl+C, do not wait for a long reply. What was written so far is saved.
            timeout_graceful_shutdown=1,
        )
    )
    threading.Thread(target=_stop_on_request, args=(server, settings), daemon=True).start()
    server.run()


def _stop_on_request(server: uvicorn.Server, settings: Settings) -> None:
    """Without a window there is no Ctrl+C. Then a file with this name asks JARVIS to stop.

    Only somebody who may write into the data folder can create it.
    """
    request = settings.stop_file
    request.unlink(missing_ok=True)  # An old one, from a time when JARVIS was not running.
    while not request.exists():
        time.sleep(LOOK_FOR_STOP_EVERY_SECONDS)
    request.unlink(missing_ok=True)
    logger.info("Stopping, as you asked")
    server.should_exit = True


if __name__ == "__main__":
    main()
