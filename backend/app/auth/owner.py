"""Who is the platform owner. Shared by the platform endpoints' gate and /auth/me."""

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.models import PlatformAdmin, User


def is_platform_owner(db: Session, settings: Settings, user: User) -> bool:
    row = db.get(PlatformAdmin, user.id)
    if row is None or row.revoked_at is not None or row.role != "platform_owner":
        return False
    if settings.is_hosted:
        owner = settings.platform_owner_email
        return owner is not None and user.email.casefold() == str(owner).casefold()
    return True
