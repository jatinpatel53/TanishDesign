"""Bills of materials: build from the design, price, check and release.

A draft BOM is built from the revision's roof layout (modules) and its newest string check
(inverters); other items are added from the catalogue by hand. Every line names the exact
datasheet version. Prices come from the organization's supplier offers or are typed with a
reference; tax rates and exchange rates are never assumed. Release freezes each line's price in an
append-only snapshot and the totals in the header, and the database keeps released BOMs unchanged.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.api.errors import AppError
from app.boms.schemas import Issue, LinePrice, OfferOption, Quoted, Totals
from app.catalogue.visibility import product_visible
from app.db.models import (
    BomHeader,
    BomLine,
    BomPriceSnapshot,
    CalculationRun,
    Manufacturer,
    Product,
    ProductCategory,
    Project,
    ProjectRevision,
    SpecVersion,
    Supplier,
    SupplierOffer,
)
from app.design.analysis import analyse
from app.design.router import load_design
from app.engineering.inputs import INVERTER_CATEGORIES
from app.jnm import service as jnm_stock

CENT = Decimal("0.01")
PASSING = ("pass", "warning")


def money(x: Decimal) -> Decimal:
    return x.quantize(CENT, ROUND_HALF_UP)


def now() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------- catalogue lines
@dataclass(frozen=True)
class SpecRow:
    product: Product
    category: str
    maker: str | None
    version: SpecVersion

    @property
    def description(self) -> str:
        name = " ".join(x for x in (self.maker, self.product.model) if x)
        mpn = f" [{self.product.mpn}]" if self.product.mpn else ""
        return f"{name}{mpn} (datasheet v{self.version.version_number})"


def spec_row(
    db: Session, org_id: uuid.UUID, product_id: uuid.UUID, version_id: uuid.UUID
) -> SpecRow:
    row = db.execute(
        select(Product, ProductCategory.code, Manufacturer.name, SpecVersion)
        .join(ProductCategory, ProductCategory.id == Product.category_id)
        .outerjoin(Manufacturer, Manufacturer.id == Product.manufacturer_id)
        .join(SpecVersion, SpecVersion.product_id == Product.id)
        .where(Product.id == product_id, SpecVersion.id == version_id, product_visible(org_id))
    ).first()
    if row is None:
        raise AppError(422, "unknown_product", "That product is not in your catalogue")
    return SpecRow(row[0], row[1], row[2], row[3])


def approved_row(
    db: Session, org_id: uuid.UUID, product_id: uuid.UUID, version_id: uuid.UUID
) -> SpecRow:
    s = spec_row(db, org_id, product_id, version_id)
    if s.version.status != "approved":
        raise AppError(
            422,
            "spec_not_approved",
            "Only the approved datasheet version of a product can be added",
        )
    return s


def new_line(
    bom: BomHeader,
    s: SpecRow,
    position: int,
    quantity: Decimal,
    unit: str,
    origin: str,
    provenance: dict[str, Any],
) -> BomLine:
    return BomLine(
        organization_id=bom.organization_id,
        bom_id=bom.id,
        position=position,
        product_id=s.product.id,
        product_specification_version_id=s.version.id,
        category_code=s.category,
        description_snapshot=s.description,
        quantity=quantity,
        unit_code=unit,
        hsn_code_snapshot=s.product.hsn_code,
        origin=origin,
        provenance=provenance,
    )


def latest_run(db: Session, r: ProjectRevision) -> CalculationRun | None:
    return db.scalar(
        select(CalculationRun)
        .where(
            CalculationRun.project_revision_id == r.id,
            CalculationRun.organization_id == r.organization_id,
            CalculationRun.calculation_type == "string_check",
        )
        .order_by(CalculationRun.created_at.desc())
        .limit(1)
    )


def current_offers(
    db: Session, org_id: uuid.UUID, product_id: uuid.UUID, region: str | None, at: datetime
) -> list[tuple[SupplierOffer, Supplier]]:
    stmt = (
        select(SupplierOffer, Supplier)
        .join(Supplier, Supplier.id == SupplierOffer.supplier_id)
        .where(
            SupplierOffer.organization_id == org_id,
            SupplierOffer.product_id == product_id,
            SupplierOffer.valid_from <= at,
            or_(SupplierOffer.valid_to.is_(None), SupplierOffer.valid_to > at),
        )
        .order_by(SupplierOffer.unit_price, SupplierOffer.created_at)
    )
    if region:
        stmt = stmt.where(SupplierOffer.region_code == region)
    return [(o, s) for o, s in db.execute(stmt).all()]


def offer_options(
    db: Session, org_id: uuid.UUID, product_id: uuid.UUID, at: datetime
) -> list[OfferOption]:
    """Every offer for the product that is current or still to come, cheapest first, so the user
    can compare suppliers, regions and dates. Expired offers are left out."""
    rows = db.execute(
        select(SupplierOffer, Supplier)
        .join(Supplier, Supplier.id == SupplierOffer.supplier_id)
        .where(
            SupplierOffer.organization_id == org_id,
            SupplierOffer.product_id == product_id,
            or_(SupplierOffer.valid_to.is_(None), SupplierOffer.valid_to > at),
        )
        .order_by(SupplierOffer.currency_code, SupplierOffer.unit_price)
    ).all()
    return [
        OfferOption(
            id=o.id,
            supplier_name=s.name,
            region_code=o.region_code,
            currency_code=o.currency_code,
            unit_price=o.unit_price,
            tax_included=o.tax_included,
            moq=o.moq,
            lead_time_days=o.lead_time_days,
            availability_status=o.availability_status,
            valid_from=o.valid_from,
            valid_to=o.valid_to,
            source=o.source,
            created_at=o.created_at,
            current=o.valid_from <= at,
        )
        for o, s in rows
    ] + [
        OfferOption(
            kind="jnm_inventory",
            id=j.id,
            supplier_name="JNM stock",
            region_code="",
            currency_code=j.currency_code,
            unit_price=j.unit_price,
            tax_included=False,
            moq=None,
            lead_time_days=None,
            availability_status="in_stock" if j.on_hand > 0 else "out_of_stock",
            valid_from=at,
            valid_to=None,
            source=j.reference,
            created_at=at,
            current=True,
            on_hand=j.on_hand,
        )
        for j in jnm_stock.items(db, org_id, product_id=product_id)
        if j.unit_price is not None
    ]


def pick_offer(db: Session, bom: BomHeader, line: BomLine, at: datetime) -> None:
    """Start a new line on the cheapest current offer in the BOM's currency (and region, when
    set). The user sees every alternative and can change it; tax is never picked.

    JNM stock (for companies JNM allows) is chosen instead when it has enough on hand and is
    cheaper than the best offer. JNM prices are before tax, so they are only compared with
    offers that are also before tax; a tax-inclusive offer cannot be compared without a tax
    rate, which is never assumed, so the offer stays."""
    best: SupplierOffer | None = None
    for o, _ in current_offers(db, bom.organization_id, line.product_id, bom.region_code, at):
        if o.currency_code == bom.currency_code:
            best = o
            break
    if bom.currency_code == jnm_stock.CURRENCY:
        stock = [
            j
            for j in jnm_stock.items(db, bom.organization_id, product_id=line.product_id)
            if j.unit_price is not None and j.on_hand >= line.quantity
        ]
        if stock:
            j = min(stock, key=lambda x: (x.unit_price, x.sku))
            assert j.unit_price is not None  # noqa: S101
            if best is None or (not best.tax_included and j.unit_price < best.unit_price):
                line.price_source = "jnm_inventory"
                line.jnm_item_id = j.id
                return
    if best is not None:
        line.price_source = "supplier_offer"
        line.supplier_offer_id = best.id


# ---------------------------------------------------------------- building a draft
def generate(
    db: Session,
    org_id: uuid.UUID,
    p: Project,
    r: ProjectRevision,
    currency: str | None,
    region: str | None,
    notes: str | None,
    actor: uuid.UUID,
) -> BomHeader:
    if db.scalar(
        select(BomHeader.id).where(
            BomHeader.project_revision_id == r.id, BomHeader.status == "draft"
        )
    ):
        raise AppError(409, "bom_draft_exists", "This revision already has a draft BOM")
    cur = currency or p.currency_code
    if not cur:
        raise AppError(422, "currency_required", "Choose the currency for this BOM")
    number = (
        db.scalar(
            select(func.max(BomHeader.bom_number)).where(BomHeader.project_revision_id == r.id)
        )
        or 0
    ) + 1
    run = latest_run(db, r)
    bom = BomHeader(
        id=uuid.uuid4(),
        organization_id=org_id,
        project_revision_id=r.id,
        bom_number=number,
        currency_code=cur,
        region_code=region,
        notes=notes,
        calculation_run_id=run.id if run else None,
        created_by=actor,
    )
    db.add(bom)
    db.flush()
    at = now()
    lines: list[BomLine] = []
    design = load_design(r)
    count = analyse(design).module_count
    m = design.module
    if m is not None and m.product_id and m.spec_version_id and count:
        s = spec_row(db, org_id, m.product_id, m.spec_version_id)
        lines.append(
            new_line(
                bom,
                s,
                len(lines) + 1,
                Decimal(count),
                "nos",
                "derived",
                {"source": "roof_layout", "revision": r.revision_number, "module_count": count},
            )
        )
    if run is not None:
        req = run.request
        s = spec_row(
            db,
            org_id,
            uuid.UUID(req["inverter_product_id"]),
            uuid.UUID(req["inverter_spec_version_id"]),
        )
        lines.append(
            new_line(
                bom,
                s,
                len(lines) + 1,
                Decimal(int(req["inverter_count"])),
                "nos",
                "derived",
                {
                    "source": "string_check",
                    "calculation_run_id": str(run.id),
                    "status": run.status,
                    "ruleset": f"{run.ruleset_id} {run.ruleset_version}",
                },
            )
        )
    for line in lines:
        pick_offer(db, bom, line, at)
        db.add(line)
    db.flush()
    return bom


def copy_bom(db: Session, old: BomHeader, old_lines: list[BomLine], actor: uuid.UUID) -> BomHeader:
    """A new draft with the same lines and price choices, to change a released BOM."""
    if db.scalar(
        select(BomHeader.id).where(
            BomHeader.project_revision_id == old.project_revision_id, BomHeader.status == "draft"
        )
    ):
        raise AppError(409, "bom_draft_exists", "This revision already has a draft BOM")
    number = (
        db.scalar(
            select(func.max(BomHeader.bom_number)).where(
                BomHeader.project_revision_id == old.project_revision_id
            )
        )
        or 0
    ) + 1
    bom = BomHeader(
        id=uuid.uuid4(),
        organization_id=old.organization_id,
        project_revision_id=old.project_revision_id,
        bom_number=number,
        currency_code=old.currency_code,
        region_code=old.region_code,
        notes=old.notes,
        calculation_run_id=old.calculation_run_id,
        supersedes_bom_id=old.id,
        created_by=actor,
    )
    db.add(bom)
    db.flush()
    for ln in old_lines:
        db.add(
            BomLine(
                organization_id=ln.organization_id,
                bom_id=bom.id,
                **{
                    c: getattr(ln, c)
                    for c in (
                        "position",
                        "product_id",
                        "product_specification_version_id",
                        "category_code",
                        "description_snapshot",
                        "quantity",
                        "unit_code",
                        "hsn_code_snapshot",
                        "origin",
                        "provenance",
                        "price_source",
                        "supplier_offer_id",
                        "jnm_item_id",
                        "manual_unit_price",
                        "manual_currency_code",
                        "manual_price_reference",
                        "tax_rate_percent",
                        "fx_rate",
                        "fx_source",
                        "notes",
                    )
                },
            )
        )
    db.flush()
    return bom


# ---------------------------------------------------------------- reading and pricing
@dataclass
class LineView:
    line: BomLine
    version_number: int
    version_status: str
    offer: SupplierOffer | None
    supplier: Supplier | None
    snapshot: BomPriceSnapshot | None
    jnm: jnm_stock.JnmItem | None = None  # live JNM stock price, while a draft and still allowed


def load_lines(db: Session, bom: BomHeader) -> list[LineView]:
    rows = db.execute(
        select(BomLine, SpecVersion.version_number, SpecVersion.status, SupplierOffer, Supplier)
        .join(SpecVersion, SpecVersion.id == BomLine.product_specification_version_id)
        .outerjoin(SupplierOffer, SupplierOffer.id == BomLine.supplier_offer_id)
        .outerjoin(Supplier, Supplier.id == SupplierOffer.supplier_id)
        .where(BomLine.bom_id == bom.id, BomLine.organization_id == bom.organization_id)
        .order_by(BomLine.position)
    ).all()
    snaps: dict[uuid.UUID, BomPriceSnapshot] = {}
    if bom.status != "draft":
        ids = [row[0].id for row in rows]
        for snap in db.scalars(
            select(BomPriceSnapshot).where(BomPriceSnapshot.bom_line_id.in_(ids))
        ):
            snaps[snap.bom_line_id] = snap
    stock: dict[uuid.UUID, jnm_stock.JnmItem] = {}
    if bom.status == "draft":
        wanted = [r[0].jnm_item_id for r in rows if r[0].price_source == "jnm_inventory"]
        stock = jnm_stock.priced(db, bom.organization_id, [i for i in wanted if i is not None])
    return [
        LineView(
            r[0],
            r[1],
            r[2],
            r[3],
            r[4],
            snaps.get(r[0].id),
            stock.get(r[0].jnm_item_id) if r[0].jnm_item_id else None,
        )
        for r in rows
    ]


def _amounts(
    qty: Decimal, unit: Decimal, fx: Decimal | None, rate: Decimal, tax_included: bool
) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    unit_in = unit * (fx if fx is not None else Decimal(1))
    unit_net = unit_in / (1 + rate / 100) if tax_included else unit_in
    net = money(unit_net * qty)
    tax = money(net * rate / 100)
    return money(unit_net), net, tax, net + tax


def line_price(bom: BomHeader, v: LineView) -> LinePrice | None:
    """Frozen price for a released BOM; live price for a draft, or None while incomplete."""
    ln = v.line
    if v.snapshot is not None:
        s = v.snapshot
        rate = s.tax_rate_percent if s.tax_rate_percent is not None else Decimal(0)
        tax_incl = bool(s.tax_inputs.get("tax_included", False))
        unit_net, net, tax, gross = _amounts(ln.quantity, s.unit_price, s.fx_rate, rate, tax_incl)
        return LinePrice(
            source_type=s.source_type,
            reference=s.source_reference,
            currency_code=s.currency_code,
            unit_price=s.unit_price,
            tax_included=tax_incl,
            fx_rate=s.fx_rate,
            unit_net=unit_net,
            net=net,
            tax=tax,
            gross=gross,
            valid_to=s.price_valid_to,
            captured_at=s.captured_at,
        )
    src = _source(v)
    if src is None or ln.tax_rate_percent is None:
        return None
    currency, unit, tax_incl, ref, valid_to = src
    fx = None if currency == bom.currency_code else ln.fx_rate
    if currency != bom.currency_code and fx is None:
        return None
    unit_net, net, tax, gross = _amounts(ln.quantity, unit, fx, ln.tax_rate_percent, tax_incl)
    return LinePrice(
        source_type=ln.price_source or "",
        reference=ref,
        currency_code=currency,
        unit_price=unit,
        tax_included=tax_incl,
        fx_rate=fx,
        unit_net=unit_net,
        net=net,
        tax=tax,
        gross=gross,
        valid_to=valid_to,
        captured_at=None,
    )


def quoted(v: LineView) -> Quoted | None:
    if v.snapshot is not None:
        s = v.snapshot
        return Quoted(
            currency_code=s.currency_code,
            unit_price=s.unit_price,
            tax_included=bool(s.tax_inputs.get("tax_included", False)),
            reference=s.source_reference,
        )
    src = _source(v)
    if src is None:
        return None
    return Quoted(currency_code=src[0], unit_price=src[1], tax_included=src[2], reference=src[3])


def _source(v: LineView) -> tuple[str, Decimal, bool, str | None, datetime | None] | None:
    ln = v.line
    if ln.price_source == "supplier_offer" and v.offer is not None:
        ref = f"{v.supplier.name if v.supplier else 'Supplier'} · {v.offer.source}"
        return (
            v.offer.currency_code,
            v.offer.unit_price,
            v.offer.tax_included,
            ref,
            v.offer.valid_to,
        )
    if ln.price_source == "jnm_inventory" and v.jnm is not None and v.jnm.unit_price is not None:
        return v.jnm.currency_code, v.jnm.unit_price, False, v.jnm.reference, None
    if (
        ln.price_source == "manual"
        and ln.manual_unit_price is not None
        and ln.manual_currency_code is not None
    ):
        return ln.manual_currency_code, ln.manual_unit_price, False, ln.manual_price_reference, None
    return None


def totals(bom: BomHeader, views: list[LineView]) -> Totals:
    net = tax = Decimal(0)
    by_rate: dict[str, Decimal] = {}
    priced = 0
    for v in views:
        pr = line_price(bom, v)
        if pr is None:
            continue
        priced += 1
        net += pr.net
        tax += pr.tax
        rate = v.snapshot.tax_rate_percent if v.snapshot else v.line.tax_rate_percent
        key = format((rate or Decimal(0)).normalize(), "f")
        by_rate[key] = by_rate.get(key, Decimal(0)) + pr.tax
    return Totals(
        currency_code=bom.currency_code,
        net=net,
        tax=tax,
        gross=net + tax,
        priced_lines=priced,
        lines=len(views),
        tax_by_rate=by_rate,
    )


# ---------------------------------------------------------------- checks before release
def issues(db: Session, bom: BomHeader, r: ProjectRevision, views: list[LineView]) -> list[Issue]:
    if bom.status != "draft":
        return []
    out: list[Issue] = []
    at = now()
    if not views:
        out.append(Issue(code="bom_empty", message="Add at least one line"))
    design = load_design(r)
    count = analyse(design).module_count
    m = design.module
    modules = [v for v in views if v.line.category_code == "pv_module"]
    if not modules:
        out.append(
            Issue(
                code="module_missing",
                message="No PV module line. Choose a catalogue module in the roof layout and "
                "place modules, or add the module by hand.",
            )
        )
    elif m is not None and m.product_id and count:
        same = [v for v in modules if v.line.product_id == m.product_id]
        qty = sum((v.line.quantity for v in same), Decimal(0))
        if not same or qty != count:
            out.append(
                Issue(
                    code="module_mismatch",
                    message=f"The roof layout has {count} of its module; the BOM has "
                    f"{qty.normalize()}.",
                )
            )
    run = latest_run(db, r)
    if run is None:
        out.append(Issue(code="string_check_missing", message="Run a string check first"))
    else:
        if run.status not in PASSING:
            out.append(
                Issue(
                    code="string_check_not_passed",
                    message=f"The newest string check is '{run.status}'. Fix it and run it again.",
                )
            )
        snap_mod = run.input_snapshot.get("module", {})
        if (
            m is not None
            and m.product_id
            and (
                snap_mod.get("product_id") != str(m.product_id)
                or snap_mod.get("spec_version_id") != str(m.spec_version_id)
                or run.output_snapshot.get("modules_connected") != count
            )
        ):
            out.append(
                Issue(
                    code="string_check_stale",
                    message="The roof layout changed after the newest string check. Run it again.",
                )
            )
        want_p = run.request.get("inverter_product_id")
        want_q = Decimal(int(run.request.get("inverter_count", 0)))
        invs = [v for v in views if v.line.category_code in INVERTER_CATEGORIES]
        got = sum((v.line.quantity for v in invs if str(v.line.product_id) == want_p), Decimal(0))
        if got != want_q or len({v.line.product_id for v in invs}) > 1:
            out.append(
                Issue(
                    code="inverter_mismatch",
                    message="The inverter lines must match the newest string check: "
                    f"{want_q.normalize()} of the checked inverter.",
                )
            )
    for v in views:
        ln = v.line
        name = ln.description_snapshot
        if v.version_status != "approved":
            out.append(
                Issue(
                    code="line_version_not_approved",
                    message=f"{name}: datasheet v{v.version_number} is {v.version_status}; "
                    "switch to the approved version",
                    line_id=ln.id,
                )
            )
        src = _source(v)
        if src is None and ln.price_source == "jnm_inventory":
            out.append(
                Issue(
                    code="jnm_stock_unavailable",
                    message=f"{name}: JNM stock is no longer offered for this item; choose "
                    "another price",
                    line_id=ln.id,
                )
            )
        elif src is None:
            out.append(Issue(code="price_missing", message=f"{name}: no price", line_id=ln.id))
        else:
            if v.jnm is not None and ln.price_source == "jnm_inventory":
                if v.jnm.on_hand < ln.quantity:
                    out.append(
                        Issue(
                            code="jnm_stock_short",
                            message=f"{name}: JNM has {v.jnm.on_hand.normalize()} in stock, "
                            f"the BOM needs {ln.quantity.normalize()}. Check delivery with JNM.",
                            line_id=ln.id,
                            blocking=False,
                        )
                    )
            currency = src[0]
            if currency != bom.currency_code and ln.fx_rate is None:
                out.append(
                    Issue(
                        code="fx_rate_missing",
                        message=f"{name}: priced in {currency}; enter the exchange rate to "
                        f"{bom.currency_code}",
                        line_id=ln.id,
                    )
                )
            if v.offer is not None and ln.price_source == "supplier_offer":
                o = v.offer
                if o.valid_from > at or (o.valid_to is not None and o.valid_to <= at):
                    out.append(
                        Issue(
                            code="offer_not_current",
                            message=f"{name}: the chosen offer is not valid today",
                            line_id=ln.id,
                        )
                    )
        if ln.tax_rate_percent is None:
            out.append(
                Issue(code="tax_rate_missing", message=f"{name}: enter the tax rate", line_id=ln.id)
            )
    return out


def release(
    db: Session, bom: BomHeader, r: ProjectRevision, views: list[LineView], actor: uuid.UUID
) -> None:
    found = issues(db, bom, r, views)
    if any(i.blocking for i in found):
        raise AppError(
            422,
            "bom_has_issues",
            "Fix the listed problems before releasing",
            [i.model_dump(mode="json") for i in found],
        )
    at = now()
    for v in views:
        src = _source(v)
        assert src is not None  # noqa: S101 - issues() guarantees a price
        currency, unit, tax_incl, ref, valid_to = src
        ln = v.line
        db.add(
            BomPriceSnapshot(
                organization_id=bom.organization_id,
                bom_line_id=ln.id,
                source_type=ln.price_source,
                supplier_offer_id=ln.supplier_offer_id
                if ln.price_source == "supplier_offer"
                else None,
                source_reference=ref,
                currency_code=currency,
                unit_price=unit,
                tax_rate_percent=ln.tax_rate_percent,
                tax_inputs={"tax_included": tax_incl},
                fx_rate=None if currency == bom.currency_code else ln.fx_rate,
                fx_source=None if currency == bom.currency_code else ln.fx_source,
                price_valid_to=valid_to,
                captured_at=at,
            )
        )
    t = totals(bom, views)
    run = latest_run(db, r)
    db.flush()
    db.execute(
        update(BomHeader)
        .where(
            BomHeader.project_revision_id == bom.project_revision_id,
            BomHeader.status == "released",
        )
        .values(status="superseded")
    )
    bom.status = "released"
    bom.released_at = at
    bom.released_by = actor
    bom.calculation_run_id = run.id if run else None
    bom.totals = t.model_dump(mode="json")
    bom.lock_version += 1
    bom.updated_at = at
    db.flush()
