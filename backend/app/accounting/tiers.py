"""Which accounting a company's plan includes, and the server-side check.

The tier comes from the plan that limits the company (its current subscription, else the default
plan). If billing is not set up (no default plan), nothing is limited and the tier is advanced,
like every other limit. Both tiers write to the same ledger, so a downgrade hides screens and
refuses new Advanced work but never removes or unbalances what was posted.
"""

from __future__ import annotations

import uuid
from typing import Literal

from sqlalchemy.orm import Session

from app.api.errors import AppError
from app.billing import entitlements

Tier = Literal["none", "basic", "advanced"]
RANK: dict[str, int] = {"none": 0, "basic": 1, "advanced": 2}
LABEL = {"basic": "Basic accounting", "advanced": "Advanced accounting"}

# What each tier unlocks (shown on the status endpoint; the screens hide what is missing).
FEATURES: dict[str, Tier] = {
    "setup": "basic",
    "accounts.read": "basic",
    "accounts.bank_cash": "basic",
    "journals.read": "basic",
    "invoices": "basic",
    "bills": "basic",
    "expenses": "basic",
    "settlements": "basic",
    "reports.basic": "basic",
    "accounts.manage": "advanced",
    "journals.manual": "advanced",
    "journals.reverse": "advanced",
    "period.lock": "advanced",
    "reports.trial_balance": "advanced",
    "reports.ledger": "advanced",
    "notes": "advanced",
    "reports.financial": "advanced",
    "year.close": "advanced",
    "gst.returns": "basic",
    "gst.amend": "advanced",
    "gst.2b": "advanced",
    "gst.annual": "advanced",
    "assets": "advanced",
    "tally.export": "advanced",
    "bank.reconcile": "advanced",
    "tds": "advanced",
}


def tier_of(db: Session, org_id: uuid.UUID) -> Tier:
    ent = entitlements.entitlement(db, org_id)
    if ent.plan is None:
        return "advanced"
    t = ent.plan.accounting_tier
    return t if t in RANK else "none"  # type: ignore[return-value]


def allowed(tier: str, feature: str) -> bool:
    return RANK[tier] >= RANK[FEATURES[feature]]


def require(db: Session, org_id: uuid.UUID, feature: str) -> Tier:
    """Raise 402 plan_upgrade_required if the company's plan does not include `feature`."""
    tier = tier_of(db, org_id)
    need = FEATURES[feature]
    if RANK[tier] < RANK[need]:
        ent = entitlements.entitlement(db, org_id)
        plan = ent.plan.name if ent.plan else "current"
        raise AppError(
            402,
            "plan_upgrade_required",
            f"Your {plan} plan does not include {LABEL[need].lower()}. "
            "Upgrade your plan to use it.",
            {"feature": feature, "required_tier": need, "current_tier": tier},
        )
    return tier
