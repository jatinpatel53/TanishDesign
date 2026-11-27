"""Which catalogue rows a tenant can see. Shared by the catalogue and sourcing APIs."""

import uuid

from sqlalchemy import ColumnElement, and_, or_

from app.db.models import Product

# Global records are shown to tenants only once released.
VISIBLE_GLOBAL = ("active", "discontinued")


def product_visible(org_id: uuid.UUID) -> ColumnElement[bool]:
    return or_(
        Product.owner_organization_id == org_id,
        and_(
            Product.owner_organization_id.is_(None),
            Product.lifecycle_status.in_(VISIBLE_GLOBAL),
        ),
    )


def like_pattern(q: str) -> str:
    """ILIKE pattern for a user's search text, with wildcards escaped (use escape='\\\\')."""
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
