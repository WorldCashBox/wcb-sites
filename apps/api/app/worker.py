from __future__ import annotations

import argparse
import logging
import signal
import sys
import time

from app.config import get_settings
from app.db import SessionLocal
from app.integrations.release_delivery import ReleaseDeliveryClient
from app.services.release_worker import ReleaseWorker

logger = logging.getLogger("app.worker")


def _configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def run_once() -> int:
    settings = get_settings()
    db = SessionLocal()
    try:
        worker = ReleaseWorker(
            db, settings, ReleaseDeliveryClient(settings)
        )
        worker.process_one()
        return 0
    finally:
        db.close()


def run_loop() -> int:
    settings = get_settings()
    stop = False

    def _handle_signal(signum, _frame) -> None:  # noqa: ANN001
        nonlocal stop
        logger.info("received signal %s; shutting down", signum)
        stop = True

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    while not stop:
        db = SessionLocal()
        try:
            worker = ReleaseWorker(
                db, settings, ReleaseDeliveryClient(settings)
            )
            processed = worker.process_one()
        except Exception:
            logger.exception("worker iteration failed")
            processed = False
        finally:
            db.close()
        if stop:
            break
        if not processed:
            time.sleep(settings.release_worker_poll_seconds)
    return 0


def main(argv: list[str] | None = None) -> int:
    _configure_logging()
    parser = argparse.ArgumentParser(description="Sites CMS release outbox worker")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Process at most one available outbox event and exit",
    )
    args = parser.parse_args(argv)
    if args.once:
        return run_once()
    return run_loop()


if __name__ == "__main__":
    sys.exit(main())
