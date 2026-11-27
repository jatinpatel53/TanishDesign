import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.api.schemas import StrictIn
from app.auth.passwords import MAX_LENGTH, MIN_LENGTH

Role = Literal[
    "owner",
    "admin",
    "engineer",
    "sales",
    "procurement",
    "warehouse",
    "catalogue_editor",
    "catalogue_approver",
    "viewer",
]


class SwitchOrgIn(StrictIn):
    organization_id: uuid.UUID


class MemberOut(BaseModel):
    membership_id: uuid.UUID
    user_id: uuid.UUID
    email: str
    full_name: str
    role: str
    joined_at: datetime


class RoleChangeIn(StrictIn):
    role: Role


class InviteIn(StrictIn):
    email: EmailStr
    role: Role


class InvitationOut(BaseModel):
    id: uuid.UUID
    email: str
    role: str
    status: str
    expires_at: datetime
    created_at: datetime


class InvitationCreatedOut(InvitationOut):
    # Returned once, to the inviter. No email provider is configured yet (Open Decision #4),
    # so the inviter shares this link. Only the token's hash is stored.
    accept_url: str


class InvitationPreviewOut(BaseModel):
    organization_name: str
    email: str
    role: str
    status: Literal["pending", "accepted", "revoked", "expired"]
    account_exists: bool


class TokenIn(StrictIn):
    # Sent in the body, never the URL, so tokens stay out of request logs.
    token: str = Field(min_length=20, max_length=200)


class AcceptIn(TokenIn):
    # Only needed when the invited email has no account yet.
    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    password: str | None = Field(default=None, min_length=MIN_LENGTH, max_length=MAX_LENGTH)

    @field_validator("full_name")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        return v.strip() if v is not None else v
