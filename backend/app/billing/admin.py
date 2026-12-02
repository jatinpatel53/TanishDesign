"""Billing command line: platform owner login, daily sweep, payment reconciliation.

    python -m app.billing.admin create-owner [--name "Full Name"]
    python -m app.billing.admin reset-owner-password
    python -m app.billing.admin grant-admin <email>
    python -m app.billing.admin revoke-admin <email>
    python -m app.billing.admin sweep
    python -m app.billing.admin reconcile [--days 35]

create-owner makes the PLATFORM_OWNER_EMAIL login (no company attached) and gives it platform-owner
access in one step. The password is asked for twice at the terminal, or read from the first line of
standard input when piped. It is never taken as an argument, so it stays out of shell history.

The sweep is also the inline task "billing.sweep" (run it daily from Cloud Scheduler once hosted).
"""

from __future__ import annotations

import argparse
import getpass
import json
import logging
import sys
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import record
from app.auth.passwords import MAX_LENGTH, MIN_LENGTH, hash_password
from app.auth.sessions import revoke_all_for_user
from app.billing import service
from app.billing.providers import get_provider
from app.core.config import get_settings
from app.db.models import PlatformAdmin, User
from app.tasks.dispatcher import task

log = logging.getLogger(__name__)


def _read_password() -> str | None:
    if sys.stdin.isatty():
        first = getpass.getpass("New password: ")
        if getpass.getpass("Repeat password: ") != first:
            print("Passwords do not match")
            return None
    else:
        # Windows PowerShell can prefix piped text with a byte-order mark; it is never part of
        # the password.
        first = sys.stdin.readline().rstrip("\r\n").lstrip("﻿")
    if not MIN_LENGTH <= len(first) <= MAX_LENGTH:
        print(f"Password must be {MIN_LENGTH} to {MAX_LENGTH} characters")
        return None
    return first


def _owner_email() -> str | None:
    owner = get_settings().platform_owner_email
    if owner is None:
        print("PLATFORM_OWNER_EMAIL must be configured first")
        return None
    return str(owner)


def _grant_owner(db: Session, user: User) -> bool:
    """Give `user` the single platform-owner row. False (with a message) if not allowed."""
    owner_email = _owner_email()
    if owner_email is None:
        return False
    if user.email.casefold() != owner_email.casefold():
        print("Only PLATFORM_OWNER_EMAIL can be granted platform-owner access")
        return False
    existing = db.scalars(
        select(PlatformAdmin).where(
            PlatformAdmin.role == "platform_owner",
            PlatformAdmin.revoked_at.is_(None),
            PlatformAdmin.user_id != user.id,
        )
    ).first()
    if existing is not None:
        print("An active platform owner already exists; revoke that account first")
        return False
    row = db.get(PlatformAdmin, user.id)
    if row is None:
        db.add(PlatformAdmin(user_id=user.id, role="platform_owner"))
    else:
        row.role, row.revoked_at = "platform_owner", None
    return True


def _create_owner(db: Session, name: str) -> int:
    email = _owner_email()
    if email is None:
        return 2
    if db.scalars(select(User).where(User.email == email)).first() is not None:
        print(
            f"An account for {email} already exists. Use reset-owner-password to set a new "
            "password, or grant-admin to give it platform-owner access."
        )
        return 2
    password = _read_password()
    if password is None:
        return 2
    user = User(email=email, full_name=name, password_hash=hash_password(password), status="active")
    db.add(user)
    db.flush()
    if not _grant_owner(db, user):
        db.rollback()
        return 2
    record(
        db,
        action="platform.owner_created",
        resource_type="user",
        resource_id=user.id,
        organization_id=None,
        actor_user_id=None,
    )
    db.commit()
    print(f"Platform owner created. Sign in as {email}, then open /admin.")
    return 0


def _reset_owner_password(db: Session) -> int:
    email = _owner_email()
    if email is None:
        return 2
    user = db.scalars(select(User).where(User.email == email)).first()
    if user is None:
        print(f"No account for {email} yet. Run create-owner first.")
        return 1
    password = _read_password()
    if password is None:
        return 2
    user.password_hash = hash_password(password)
    if user.status == "disabled":
        user.status = "active"
    revoke_all_for_user(db, user.id)  # every browser signed in with the old password is signed out
    record(
        db,
        action="platform.owner_password_reset",
        resource_type="user",
        resource_id=user.id,
        organization_id=None,
        actor_user_id=None,
    )
    db.commit()
    print("Password changed. All earlier sign-ins for this account were ended.")
    return 0


@task("billing.sweep")
def _sweep_task(payload: dict[str, Any]) -> None:
    from app.db.session import _session_factory

    with _session_factory()() as db:
        log.info("billing sweep", extra={"counts": service.sweep(db)})


def main(argv: list[str] | None = None) -> int:
    from app.db.session import _session_factory

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    co = sub.add_parser("create-owner")
    co.add_argument("--name", default="Platform Owner")
    sub.add_parser("reset-owner-password")
    g = sub.add_parser("grant-admin")
    g.add_argument("email")
    r = sub.add_parser("revoke-admin")
    r.add_argument("email")
    sub.add_parser("sweep")
    rc = sub.add_parser("reconcile")
    rc.add_argument("--days", type=int, default=35)
    args = ap.parse_args(argv)
    with _session_factory()() as db:
        if args.cmd == "create-owner":
            return _create_owner(db, args.name.strip() or "Platform Owner")
        if args.cmd == "reset-owner-password":
            return _reset_owner_password(db)
        if args.cmd in ("grant-admin", "revoke-admin"):
            user = db.scalars(select(User).where(User.email == args.email)).first()
            if user is None:
                print(f"no user with email {args.email}")
                return 1
            row = db.get(PlatformAdmin, user.id)
            granting = args.cmd == "grant-admin"
            if granting:
                if not _grant_owner(db, user):
                    return 2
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
