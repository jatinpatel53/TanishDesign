import logging
import uuid
from datetime import timedelta

from fastapi import APIRouter, Request, Response, status
from sqlalchemy import func, select, update

from app.api.errors import AppError
from app.audit import record
from app.auth.deps import AuthDep, DbDep, OptionalAuthDep, SettingsDep, client_ip
from app.auth.passwords import hash_password
from app.auth.router import me_response
from app.auth.schemas import MeOut
from app.auth.sessions import create_session, now, set_session_cookies
from app.auth.tokens import hash_token, new_token
from app.billing import entitlements
from app.db.models import Invitation, Membership, Organization, User
from app.tenancy.context import AnyManagerDep, AnyTenantDep, TenantContext
from app.tenancy.schemas import (
    AcceptIn,
    InvitationCreatedOut,
    InvitationOut,
    InvitationPreviewOut,
    InviteIn,
    MemberOut,
    RoleChangeIn,
    SwitchOrgIn,
    TokenIn,
)

log = logging.getLogger(__name__)
router = APIRouter(tags=["organizations"])
INVITE_TTL = timedelta(days=7)


# ---------------------------------------------------------------- active organization
@router.post("/api/v1/auth/active-organization")
def switch_organization(
    body: SwitchOrgIn, auth: AuthDep, db: DbDep, settings: SettingsDep
) -> MeOut:
    ok = db.scalar(
        select(Membership.id)
        .join(Organization, Organization.id == Membership.organization_id)
        .where(
            Membership.organization_id == body.organization_id,
            Membership.user_id == auth.user.id,
            Membership.status == "active",
            Organization.status == "active",
        )
    )
    if ok is None:
        # 404, not 403: do not reveal whether another tenant's organization exists.
        raise AppError(404, "not_found", "Organization not found")
    previous = auth.session.active_organization_id
    auth.session.active_organization_id = body.organization_id
    if previous != body.organization_id:
        record(
            db,
            action="auth.organization_switched",
            resource_type="organization",
            resource_id=body.organization_id,
            organization_id=body.organization_id,
            actor_user_id=auth.user.id,
        )
    db.commit()
    return me_response(db, settings, auth.user, auth.session)


# ---------------------------------------------------------------- members
def _member_in_org(db: DbDep, tenant: TenantContext, membership_id: uuid.UUID) -> Membership:
    m = db.scalar(
        select(Membership).where(
            Membership.id == membership_id,
            Membership.organization_id == tenant.organization_id,
            Membership.status == "active",
        )
    )
    if m is None:
        raise AppError(404, "not_found", "Member not found")
    return m


def _owner_count(db: DbDep, org_id: uuid.UUID) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(Membership)
            .where(
                Membership.organization_id == org_id,
                Membership.role == "owner",
                Membership.status == "active",
            )
        )
        or 0
    )


def _guard_target(db: DbDep, tenant: TenantContext, target: Membership) -> None:
    if target.id == tenant.membership_id:
        raise AppError(403, "cannot_change_self", "You cannot change or remove your own membership")
    if target.role == "owner" and tenant.role != "owner":
        raise AppError(403, "forbidden", "Only an owner can change another owner")


@router.get("/api/v1/organization/members")
def list_members(tenant: AnyTenantDep, db: DbDep) -> list[MemberOut]:
    rows = db.execute(
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.organization_id == tenant.organization_id, Membership.status == "active")
        .order_by(User.full_name)
    ).all()
    return [
        MemberOut(
            membership_id=m.id,
            user_id=u.id,
            email=u.email,
            full_name=u.full_name,
            role=m.role,
            joined_at=m.created_at,
        )
        for m, u in rows
    ]


@router.patch("/api/v1/organization/members/{membership_id}")
def change_role(
    membership_id: uuid.UUID, body: RoleChangeIn, tenant: AnyManagerDep, db: DbDep
) -> MemberOut:
    target = _member_in_org(db, tenant, membership_id)
    _guard_target(db, tenant, target)
    if body.role == "owner" and tenant.role != "owner":
        raise AppError(403, "forbidden", "Only an owner can make someone an owner")
    if (
        target.role == "owner"
        and body.role != "owner"
        and _owner_count(db, target.organization_id) <= 1
    ):
        raise AppError(409, "last_owner", "An organization must keep at least one owner")
    old_role = target.role
    target.role = body.role
    if old_role != body.role:
        record(
            db,
            action="member.role_changed",
            resource_type="membership",
            resource_id=target.id,
            organization_id=tenant.organization_id,
            actor_user_id=tenant.user_id,
            metadata={"user_id": str(target.user_id), "from": old_role, "to": body.role},
        )
    db.commit()
    user = db.get(User, target.user_id)
    assert user is not None  # noqa: S101 - FK guarantees the row
    return MemberOut(
        membership_id=target.id,
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=target.role,
        joined_at=target.created_at,
    )


@router.delete(
    "/api/v1/organization/members/{membership_id}", status_code=status.HTTP_204_NO_CONTENT
)
def remove_member(membership_id: uuid.UUID, tenant: AnyManagerDep, db: DbDep) -> None:
    target = _member_in_org(db, tenant, membership_id)
    _guard_target(db, tenant, target)
    if target.role == "owner" and _owner_count(db, target.organization_id) <= 1:
        raise AppError(409, "last_owner", "An organization must keep at least one owner")
    target.status = "revoked"
    record(
        db,
        action="member.removed",
        resource_type="membership",
        resource_id=target.id,
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        metadata={"user_id": str(target.user_id), "role": target.role},
    )
    db.commit()


# ---------------------------------------------------------------- invitations (manager side)
def _invitation_out(inv: Invitation) -> InvitationOut:
    return InvitationOut(
        id=inv.id,
        email=inv.email,
        role=inv.role,
        status=inv.status,
        expires_at=inv.expires_at,
        created_at=inv.created_at,
    )


def _expire_stale(db: DbDep, org_id: uuid.UUID | None = None) -> None:
    q = update(Invitation).where(Invitation.status == "pending", Invitation.expires_at <= now())
    if org_id is not None:
        q = q.where(Invitation.organization_id == org_id)
    db.execute(q.values(status="expired"))


@router.get("/api/v1/organization/invitations")
def list_invitations(tenant: AnyManagerDep, db: DbDep) -> list[InvitationOut]:
    _expire_stale(db, tenant.organization_id)
    db.commit()
    rows = db.scalars(
        select(Invitation)
        .where(Invitation.organization_id == tenant.organization_id, Invitation.status == "pending")
        .order_by(Invitation.created_at.desc())
    ).all()
    return [_invitation_out(i) for i in rows]


@router.post("/api/v1/organization/invitations", status_code=status.HTTP_201_CREATED)
def create_invitation(
    body: InviteIn, tenant: AnyManagerDep, db: DbDep, settings: SettingsDep
) -> InvitationCreatedOut:
    if body.role == "owner" and tenant.role != "owner":
        raise AppError(403, "forbidden", "Only an owner can invite an owner")
    email = str(body.email)
    already = db.scalar(
        select(Membership.id)
        .join(User, User.id == Membership.user_id)
        .where(
            Membership.organization_id == tenant.organization_id,
            Membership.status == "active",
            User.email == email,
        )
    )
    if already is not None:
        raise AppError(409, "already_member", "This person is already a member")
    # A new invitation replaces any pending one for the same email.
    db.execute(
        update(Invitation)
        .where(
            Invitation.organization_id == tenant.organization_id,
            Invitation.email == email,
            Invitation.status == "pending",
        )
        .values(status="revoked")
    )
    if tenant.kind == "company":  # supplier accounts have no plan limits
        entitlements.check(db, tenant.organization_id, "members")
    token = new_token()
    inv = Invitation(
        organization_id=tenant.organization_id,
        email=email,
        role=body.role,
        token_hash=hash_token(token),
        invited_by=tenant.user_id,
        expires_at=now() + INVITE_TTL,
    )
    db.add(inv)
    db.flush()
    record(
        db,
        action="invitation.created",
        resource_type="invitation",
        resource_id=inv.id,
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        metadata={"email": email, "role": body.role},
    )
    db.commit()
    log.info("invitation created", extra={"fields": {"invitation_id": str(inv.id)}})
    return InvitationCreatedOut(
        **_invitation_out(inv).model_dump(),
        # Fragment (#) so the token never reaches any server log.
        accept_url=f"{settings.public_app_url.rstrip('/')}/invite#{token}",
    )


@router.delete(
    "/api/v1/organization/invitations/{invitation_id}", status_code=status.HTTP_204_NO_CONTENT
)
def revoke_invitation(invitation_id: uuid.UUID, tenant: AnyManagerDep, db: DbDep) -> None:
    inv = db.scalar(
        select(Invitation).where(
            Invitation.id == invitation_id,
            Invitation.organization_id == tenant.organization_id,
            Invitation.status == "pending",
        )
    )
    if inv is None:
        raise AppError(404, "not_found", "Invitation not found")
    inv.status = "revoked"
    record(
        db,
        action="invitation.revoked",
        resource_type="invitation",
        resource_id=inv.id,
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        metadata={"email": inv.email},
    )
    db.commit()


# ---------------------------------------------------------------- invitations (invitee side)
def _find_by_token(db: DbDep, token: str) -> Invitation:
    _expire_stale(db)
    db.flush()
    inv = db.scalar(select(Invitation).where(Invitation.token_hash == hash_token(token)))
    if inv is None:
        raise AppError(404, "not_found", "Invitation not found")
    return inv


@router.post("/api/v1/invitations/preview")
def preview_invitation(body: TokenIn, db: DbDep) -> InvitationPreviewOut:
    inv = _find_by_token(db, body.token)
    db.commit()
    org = db.get(Organization, inv.organization_id)
    assert org is not None  # noqa: S101
    exists = db.scalar(select(User.id).where(User.email == inv.email)) is not None
    return InvitationPreviewOut(
        organization_name=org.name,
        email=inv.email,
        role=inv.role,
        status=inv.status,
        account_exists=exists,
    )


@router.post("/api/v1/invitations/accept")
def accept_invitation(
    body: AcceptIn,
    request: Request,
    response: Response,
    auth: OptionalAuthDep,
    db: DbDep,
    settings: SettingsDep,
) -> MeOut:
    inv = _find_by_token(db, body.token)
    if inv.status != "pending":
        db.commit()
        raise AppError(410, "invitation_invalid", f"This invitation is {inv.status}")

    if auth is not None:
        if auth.user.email.lower() != inv.email.lower():
            raise AppError(
                403, "email_mismatch", "This invitation is for a different email address"
            )
        user = auth.user
    else:
        if db.scalar(select(User.id).where(User.email == inv.email)) is not None:
            raise AppError(409, "account_exists", "Sign in with this email to accept")
        if not body.full_name or not body.password:
            raise AppError(422, "details_required", "Your name and a password are required")
        user = User(
            email=inv.email,
            full_name=body.full_name,
            password_hash=hash_password(body.password),
            status="active",
        )
        db.add(user)
        db.flush()

    m = db.scalar(
        select(Membership).where(
            Membership.organization_id == inv.organization_id, Membership.user_id == user.id
        )
    )
    if m is None:
        m = Membership(
            organization_id=inv.organization_id, user_id=user.id, role=inv.role, status="active"
        )
        db.add(m)
    elif m.status != "active":
        m.status = "active"
        m.role = inv.role
    inv.status = "accepted"
    inv.accepted_at = now()
    db.flush()
    record(
        db,
        action="invitation.accepted",
        resource_type="invitation",
        resource_id=inv.id,
        organization_id=inv.organization_id,
        actor_user_id=user.id,
        metadata={"new_account": auth is None},
    )
    record(
        db,
        action="member.joined",
        resource_type="membership",
        resource_id=m.id,
        organization_id=inv.organization_id,
        actor_user_id=user.id,
        metadata={"role": m.role, "invited_by": str(inv.invited_by) if inv.invited_by else None},
    )

    if auth is not None:
        sess = auth.session
        sess.active_organization_id = inv.organization_id
    else:
        db.flush()
        sess, token = create_session(
            db, settings, user, ip=client_ip(request), user_agent=request.headers.get("user-agent")
        )
        set_session_cookies(response, settings, token)
    db.commit()
    return me_response(db, settings, user, sess)
