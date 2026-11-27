import uuid

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.api.schemas import StrictIn
from app.auth.passwords import MAX_LENGTH, MIN_LENGTH


class RegisterIn(StrictIn):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=MIN_LENGTH, max_length=MAX_LENGTH)
    organization_name: str = Field(min_length=1, max_length=200)

    @field_validator("full_name", "organization_name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be blank")
        return v


class LoginIn(StrictIn):
    email: EmailStr
    password: str = Field(min_length=1, max_length=MAX_LENGTH)


class MembershipOut(BaseModel):
    organization_id: uuid.UUID
    organization_name: str
    organization_slug: str
    role: str


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str


class MeOut(BaseModel):
    user: UserOut
    active_organization_id: uuid.UUID | None
    memberships: list[MembershipOut]
