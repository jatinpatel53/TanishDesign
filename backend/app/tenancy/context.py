"""Tenant context. The organization always comes from the signed-in session's active
organization plus a live membership check — never from a request body, query or path.

Two kinds of organization exist (ADR-0004): companies, which use the whole product, and
marketplace suppliers, which only sell. TenantDep admits companies only, so every existing
company endpoint stays closed to supplier accounts; AnyTenantDep (team management) admits both,
and app.market.deps.SupplierDep admits suppliers only."""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends
from sqlalchemy import select

from app.api.errors import AppError
from app.auth.deps import AuthDep, DbDep
from app.auth.sessions import AuthContext
from app.db.models import ROLES, Membership, Organization

# Who may manage members and invitations.
MEMBER_MANAGERS: frozenset[str] = frozenset({"owner", "admin"})


@dataclass(frozen=True)
class TenantContext:
    auth: AuthContext
    organization_id: uuid.UUID
    membership_id: uuid.UUID
    role: str
    kind: str = "company"

    @property
    def user_id(self) -> uuid.UUID:
        return self.auth.user.id


def any_tenant(auth: AuthDep, db: DbDep) -> TenantContext:
    org_id = auth.session.active_organization_id
    if org_id is None:
        raise AppError(409, "no_active_organization", "Choose an organization first")
    row = db.execute(
        select(Membership.id, Membership.role, Organization.kind)
        .join(Organization, Organization.id == Membership.organization_id)
        .where(
            Membership.organization_id == org_id,
            Membership.user_id == auth.user.id,
            Membership.status == "active",
            Organization.status == "active",
        )
    ).first()
    if row is None:
        # Membership was revoked or the organization suspended after the session chose it.
        raise AppError(403, "not_a_member", "You no longer have access to this organization")
    return TenantContext(
        auth=auth, organization_id=org_id, membership_id=row[0], role=row[1], kind=row[2]
    )


AnyTenantDep = Annotated[TenantContext, Depends(any_tenant)]


def current_tenant(tenant: AnyTenantDep) -> TenantContext:
    """A company. Supplier accounts get 403 here."""
    if tenant.kind != "company":
        raise AppError(403, "company_only", "This is available to company accounts only")
    return tenant


TenantDep = Annotated[TenantContext, Depends(current_tenant)]


def require_role(*roles: str) -> Callable[[TenantContext], TenantContext]:
    unknown = set(roles) - set(ROLES)
    if unknown:
        raise ValueError(f"unknown roles: {sorted(unknown)}")
    allowed = frozenset(roles)

    def check(tenant: TenantDep) -> TenantContext:
        if tenant.role not in allowed:
            raise AppError(403, "forbidden", "Your role does not allow this action")
        return tenant

    return check


def require_any_role(*roles: str) -> Callable[[TenantContext], TenantContext]:
    """Like require_role, for either kind of organization."""
    allowed = frozenset(roles)

    def check(tenant: AnyTenantDep) -> TenantContext:
        if tenant.role not in allowed:
            raise AppError(403, "forbidden", "Your role does not allow this action")
        return tenant

    return check


ManagerDep = Annotated[TenantContext, Depends(require_role(*MEMBER_MANAGERS))]
AnyManagerDep = Annotated[TenantContext, Depends(require_any_role(*MEMBER_MANAGERS))]
