"""Start the server with: python -m backend"""

import sys

import uvicorn

from backend.config.settings import Settings
from backend.database.database import Database
from backend.errors import StorageFailed
from backend.main import create_app


def main() -> None:
    settings = Settings()
    try:
        Database(settings.database).close()  # A clear message now beats a long error later.
    except StorageFailed as error:
        sys.exit(f"{error.message}\n{error.hint}")
    uvicorn.run(
        create_app(settings),
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level.lower(),
        # After Ctrl+C, do not wait for a long reply. What was written so far is saved.
        timeout_graceful_shutdown=1,
    )


if __name__ == "__main__":
    main()
