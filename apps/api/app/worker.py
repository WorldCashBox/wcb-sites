from __future__ import annotations

import argparse
import logging
import signal
import sys
import time
from collections.abc import Callable

from app.config import Settings, get_settings
from app.db import SessionLocal, check_database
from app.integrations.release_delivery import (
    ReleaseDeliveryClient,
    ReleaseDeliveryError,
)
from app.services.release_worker import ReleaseWorker

logger = logging.getLogger("app.worker")


def _configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def _require_worker_settings(settings: Settings) -> None:
    """Validate worker config without ever logging secret values."""
    try:
        settings.validate_worker_configuration()
    except RuntimeError as exc:
        logger.error("worker startup refused: %s", exc)
        raise


def run_once(settings: Settings | None = None) -> int:
    settings = settings or get_settings()
    _require_worker_settings(settings)
    db = SessionLocal()
    try:
        worker = ReleaseWorker(
            db, settings, ReleaseDeliveryClient(settings)
        )
        worker.process_one()
        return 0
    finally:
        db.close()


def run_loop(settings: Settings | None = None) -> int:
    settings = settings or get_settings()
    _require_worker_settings(settings)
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


def run_check(
    settings: Settings | None = None,
    *,
    delivery_client: ReleaseDeliveryClient | None = None,
    database_probe: Callable[[], bool] | None = None,
) -> int:
    """Non-mutating readiness probe for Docker healthchecks and deploy waits.

    Verifies worker configuration, PostgreSQL connectivity, and receiver
    deployment status. Never claims outbox work or writes CMS tables.
    """
    settings = settings or get_settings()
    try:
        _require_worker_settings(settings)
    except RuntimeError:
        return 1

    probe = database_probe or check_database
    try:
        db_ok = bool(probe())
    except Exception:
        logger.exception("worker check failed: database probe error")
        return 1
    if not db_ok:
        logger.error("worker check failed: database unavailable")
        return 1

    client = delivery_client or ReleaseDeliveryClient(settings)
    try:
        status = client.get_deployment()
    except ReleaseDeliveryError as exc:
        logger.error(
            "worker check failed: receiver deployment status unavailable (%s)",
            exc.code,
        )
        return 1
    except Exception:
        logger.exception("worker check failed: receiver probe error")
        return 1

    # Log only presence, never the full receiver payload or secrets.
    logger.info(
        "worker check ok: database reachable; receiver status readable (%s)",
        "release_present" if status.release_id is not None else "release_absent",
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    _configure_logging()
    parser = argparse.ArgumentParser(description="Sites CMS release outbox worker")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Process at most one available outbox event and exit",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Validate configuration, database, and receiver without claiming work",
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    if args.check:
        return run_check(settings)
    try:
        _require_worker_settings(settings)
    except RuntimeError:
        return 1
    if args.once:
        return run_once(settings)
    return run_loop(settings)


if __name__ == "__main__":
    sys.exit(main())
