"""Batch commands for Cloud Run Jobs: python -m app.jobs <command>."""

import argparse
import logging
import sys

from app.core.config import get_settings
from app.core.logging import configure_logging


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.jobs")
    parser.add_argument("command", choices=["cleanup", "market"])
    args = parser.parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level, settings.gcp_project_id)
    log = logging.getLogger("app.jobs")

    from app.db.session import get_db
    from app.jobs.cleanup import run_cleanup
    from app.storage.blobstore import get_blobstore

    if args.command == "cleanup":
        db = next(get_db())
        try:
            result = run_cleanup(db, get_blobstore())
        finally:
            db.close()
        log.info("cleanup finished", extra={"fields": result})
    elif args.command == "market":
        from app.market.payments import get_market_payments
        from app.market.service import sweep

        db = next(get_db())
        try:
            result = sweep(db, get_market_payments())
        finally:
            db.close()
        log.info("marketplace sweep finished", extra={"fields": result})
    return 0


if __name__ == "__main__":
    sys.exit(main())
