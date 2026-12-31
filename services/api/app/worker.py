"""Housekeeping in its own process: python -m app.worker [--once]"""

import logging
import signal
import sys
import time
from pathlib import Path

from .config import load_settings
from .errors import VaultoraError
from .migrate import require_current_schema
from .observability import configure_logging
from .services import build_services

# Touched after every successful round. The container health check reads its age.
HEARTBEAT = Path("/tmp/worker-heartbeat")  # noqa: S108

log = logging.getLogger("vaultora")


def main(once: bool) -> int:
    # Process 1 in a container ignores SIGTERM unless it asks for it. Without this
    # line, every stop waits for the grace period, then kills the worker.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    configure_logging()
    settings = load_settings()
    services = build_services(settings)
    services.database.open()
    require_current_schema(services.database)
    try:
        while True:
            try:
                result = services.uploads.clean_up() | services.retention.run()
                HEARTBEAT.touch()
                if once or any(result.values()):
                    log.info("cleanup_round", extra={"result": result})
                if once:
                    return 0
            except VaultoraError as exc:
                # A store is down. Nothing is lost: the next round tries again.
                log.warning("cleanup_failed", extra={"code": exc.code})
                if once:
                    return 1
            time.sleep(settings.worker_interval_seconds)
    finally:
        services.database.close()


if __name__ == "__main__":
    sys.exit(main(once="--once" in sys.argv[1:]))
