"""Who may do what on the marketplace. Organization and kind always come from the session."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.errors import AppError
from app.tenancy.context import AnyTenantDep, TenantContext, require_role

SELLER_ROLES = frozenset({"owner", "admin", "sales"})
BUYER_ROLES = ("owner", "admin", "procurement")
RECEIVER_ROLES = ("owner", "admin", "procurement", "warehouse")


def supplier(tenant: AnyTenantDep) -> TenantContext:
    if tenant.kind != "supplier":
        raise AppError(403, "supplier_only", "This is available to supplier accounts only")
    return tenant


SupplierDep = Annotated[TenantContext, Depends(supplier)]


def seller(tenant: SupplierDep) -> TenantContext:
    if tenant.role not in SELLER_ROLES:
        raise AppError(403, "forbidden", "Your role does not allow this action")
    return tenant


def supplier_manager(tenant: SupplierDep) -> TenantContext:
    if tenant.role not in ("owner", "admin"):
        raise AppError(403, "forbidden", "Only an owner or admin can change this")
    return tenant


SellerDep = Annotated[TenantContext, Depends(seller)]
SupplierManagerDep = Annotated[TenantContext, Depends(supplier_manager)]
BuyerDep = Annotated[TenantContext, Depends(require_role(*BUYER_ROLES))]
ReceiverDep = Annotated[TenantContext, Depends(require_role(*RECEIVER_ROLES))]
