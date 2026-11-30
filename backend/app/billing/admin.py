"""Billing command line: platform admins, daily sweep, payment reconciliation.

    python -m app.billing.admin grant-admin <email>
    python -m app.billing.admin revoke-admin <email>
    python -m app.billing.admin sweep
    python -m app.billing.admin reconcile [--days 35]

The sweep is also the inline task "billing.sweep" (run it daily from Cloud Scheduler once hosted).
"""

from __future__ import annotations

import argparse
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from app.audit import record
from app.billing import service
from app.billing.providers import get_provider
from app.db.models import PlatformAdmin, User
from app.tasks.dispatcher import task

log = logging.getLogger(__name__)


@task("billing.sweep")
def _sweep_task(payload: dict[str, Any]) -> None:
    from app.db.session import _session_factory

    with _session_factory()() as db:
        log.info("billing sweep", extra={"counts": service.sweep(db)})


def main(argv: list[str] | None = None) -> int:
    from app.db.session import _session_factory

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("grant-admin")
    g.add_argument("email")
    r = sub.add_parser("revoke-admin")
    r.add_argument("email")
    sub.add_parser("sweep")
    rc = sub.add_parser("reconcile")
    rc.add_argument("--days", type=int, default=35)
    args = ap.parse_args(argv)
    with _session_factory()() as db:
        if args.cmd in ("grant-admin", "revoke-admin"):
            user = db.scalars(select(User).where(User.email == args.email)).first()
            if user is None:
                print(f"no user with email {args.email}")
                return 1
            row = db.get(PlatformAdmin, user.id)
            granting = args.cmd == "grant-admin"
            if granting:
                if row is None:
                    db.add(PlatformAdmin(user_id=user.id, role="platform_owner"))
                else:
                    row.role, row.revoked_at = "platform_owner", None
            elif row is not None and row.revoked_at is None:
                row.revoked_at = datetime.now(UTC)
            record(
                db,
                action="platform.admin_granted",
                resource_type="user",
                resource_id=user.id,
                organization_id=None,
                actor_user_id=None,
                metadata={"granted": granting},
            )
            db.commit()
            print(f"{args.cmd} done")
            return 0
        if args.cmd == "sweep":
            print(json.dumps(service.sweep(db)))
            return 0
        rep = service.reconcile(db, get_provider(), datetime.now(UTC) - timedelta(days=args.days))
        print(
            json.dumps(
                {
                    "ok": rep.ok,
                    "checked": rep.checked,
                    "missing_locally": rep.missing_locally,
                    "missing_at_provider": rep.missing_at_provider,
                    "mismatched": rep.mismatched,
                },
                indent=2,
            )
        )
        return 0 if rep.ok else 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
