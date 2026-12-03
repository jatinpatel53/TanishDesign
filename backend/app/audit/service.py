"""Write audit events in the same transaction as the change they describe, so an event
exists only if the change was committed. Rows are append-only (database trigger)."""

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.core.logging import request_id_var
from app.db.models import AuditEvent

# Every action the application records. Keep this list in sync with docs/API_CONVENTIONS.md.
ACTIONS: frozenset[str] = frozenset(
    {
        "user.registered",
        "organization.created",
        "auth.login",
        "auth.logout",
        "auth.organization_switched",
        "member.role_changed",
        "member.removed",
        "member.joined",
        "invitation.created",
        "invitation.revoked",
        "invitation.accepted",
        "file.uploaded",
        "file.rejected",
        "catalogue.manufacturer_created",
        "product.created",
        "product.updated",
        "spec_version.created",
        "spec_version.updated",
        "spec_version.submitted",
        "spec_version.returned",
        "spec_version.approved",
        "spec_version.retired",
        "supplier.created",
        "supplier.updated",
        "offer.created",
        "offer.updated",
        "offer.replaced",
        "offers.exported",
        "catalogue.exported",
        "import.created",
        "import.published",
        "import.cancelled",
        "import.expired",
        "file.expired",
        "customer.created",
        "customer.updated",
        "customer.archived",
        "customer.contact_added",
        "customer.contact_updated",
        "customer.contact_removed",
        "customers.exported",
        "site.created",
        "site.updated",
        "site.archived",
        "project.created",
        "project.updated",
        "project.status_changed",
        "project.revision_created",
        "project.revision_submitted",
        "project.revision_returned",
        "project.revision_released",
        "engineering.string_check_run",
        "engineering.batch_rerun",
        "bom.created",
        "bom.line_added",
        "bom.line_removed",
        "bom.released",
        "document.generated",
        "branding.updated",
        "billing.checkout_started",
        "tsd_stock.source_set",
        "tsd_stock.access_granted",
        "tsd_stock.access_revoked",
        "billing.subscription_started",
        "billing.subscription_ended",
        "billing.subscription_cancel_requested",
        "billing.subscription_granted",
        "billing.plan_created",
        "billing.plan_updated",
        "platform.admin_granted",
        "platform.owner_created",
        "platform.owner_password_reset",
        "platform.organization_suspended",
        "platform.organization_reactivated",
        "platform.user_disabled",
        "platform.user_enabled",
        "platform.user_signed_out",
        "inventory.warehouse_created",
        "inventory.warehouse_updated",
        "inventory.item_created",
        "inventory.item_updated",
        "inventory.movement_posted",
        "inventory.movement_reversed",
        "inventory.transfer_posted",
        "procurement.request_created",
        "procurement.request_updated",
        "procurement.request_submitted",
        "procurement.request_approved",
        "procurement.request_rejected",
        "procurement.request_cancelled",
        "procurement.quote_requested",
        "procurement.quote_recorded",
        "procurement.quote_declined",
        "procurement.order_created",
        "procurement.order_updated",
        "procurement.order_issued",
        "procurement.order_cancelled",
        "procurement.order_closed",
        "procurement.order_received",
        "market.supplier_registered",
        "market.supplier_profile_updated",
        "market.supplier_reviewed",
        "market.payout_account_set",
        "market.settings_updated",
        "market.listing_created",
        "market.listing_updated",
        "market.rfq_created",
        "market.rfq_cancelled",
        "market.rfq_closed",
        "market.proposal_submitted",
        "market.proposal_withdrawn",
        "market.proposal_accepted",
        "market.order_created",
        "market.order_paid",
        "market.order_accepted",
        "market.order_shipped",
        "market.order_delivered",
        "market.order_disputed",
        "market.order_settled",
        "market.order_settle_failed",
        "market.order_cancelled",
        "market.order_refunded",
        "lead.created",
        "lead.updated",
        "lead.assigned",
        "lead.stage_changed",
        "lead.activity_logged",
        "lead.converted",
        "lead.deleted",
        "leads.exported",
        "leads.imported",
        "lead_form.updated",
        "lead_form.rotated",
        "accounting.set_up",
        "accounting.settings_updated",
        "accounting.period_locked",
        "accounting.account_created",
        "accounting.account_updated",
        "accounting.journal_posted",
        "accounting.journal_reversed",
        "accounting.invoice_drafted",
        "accounting.invoice_issued",
        "accounting.invoice_cancelled",
        "accounting.bill_recorded",
        "accounting.bill_cancelled",
        "accounting.expense_recorded",
        "accounting.expense_cancelled",
        "accounting.receipt_recorded",
        "accounting.payment_recorded",
        "accounting.settlement_cancelled",
        "accounting.note_recorded",
        "accounting.note_cancelled",
        "accounting.year_closed",
        "accounting.year_reopened",
    }
)

# Never store secrets in audit metadata, even by accident.
_FORBIDDEN_KEYS = ("password", "token", "secret", "hash", "cookie")


def _check_metadata(meta: dict[str, Any]) -> None:
    for key in meta:
        k = key.lower()
        if any(bad in k for bad in _FORBIDDEN_KEYS):
            raise ValueError(f"audit metadata key not allowed: {key}")


def record(
    db: Session,
    *,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID | None,
    organization_id: uuid.UUID | None,
    actor_user_id: uuid.UUID | None,
    metadata: dict[str, Any] | None = None,
    acting_as_platform: bool = False,
) -> AuditEvent:
    """Add an audit event to the current transaction. The caller commits.

    acting_as_platform marks changes the platform owner made to another company or account."""
    if action not in ACTIONS:
        raise ValueError(f"unknown audit action: {action}")
    meta = metadata or {}
    _check_metadata(meta)
    rid = request_id_var.get()
    event = AuditEvent(
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        acting_as_platform=acting_as_platform,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        request_id=rid,
        metadata_=meta,
    )
    db.add(event)
    return event
