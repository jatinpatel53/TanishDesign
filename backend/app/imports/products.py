"""Turn text rows into validated product data, and find duplicates.

A row is one of:
- error: something must be fixed in the file (each problem is listed),
- duplicate: the product already exists in this organization, or earlier in the same file,
- valid: it will be created as a draft product when the import is published.
Unknown values stay unknown: a blank cell is never stored as 0 or ''."""

import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.catalogue.normalize import normalize_mpn, normalize_name
from app.catalogue.specs import SPECS, SpecField, fields_for, validate_spec
from app.db.models import Manufacturer, Product, ProductCategory
from app.imports.parsing import ImportFileError, Row

IMPORTER_VERSION = "products-1"

IDENTITY_COLUMNS: tuple[str, ...] = (
    "category",
    "manufacturer",
    "model",
    "mpn",
    "sku",
    "gtin",
    "hsn_code",
    "country_of_origin",
    "source_reference",
)
REQUIRED_COLUMNS = ("category", "model")
SPEC_COLUMNS: frozenset[str] = frozenset(f.key for fs in SPECS.values() for f in fs)

_NUMBER = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$")
_TRUE = {"true", "yes", "y", "1"}
_FALSE = {"false", "no", "n", "0"}
_PATTERNS = {
    "gtin": (re.compile(r"^[0-9]{8,14}$"), "must be 8 to 14 digits"),
    "hsn_code": (re.compile(r"^[0-9]{4,8}$"), "must be 4 to 8 digits"),
    "country_of_origin": (re.compile(r"^[A-Z]{2}$"), "must be a 2-letter country code like IN"),
}
_MAX_LEN = {"model": 200, "manufacturer": 200, "mpn": 100, "sku": 100, "source_reference": 500}


def template_columns(category_code: str | None) -> list[str]:
    cols = list(IDENTITY_COLUMNS)
    if category_code:
        cols += [f.key for f in fields_for(category_code)]
    return cols


def check_columns(headers: list[str]) -> None:
    unknown = [h for h in headers if h not in IDENTITY_COLUMNS and h not in SPEC_COLUMNS]
    if unknown:
        raise ImportFileError(
            f"Unknown column(s): {', '.join(unknown[:10])}. Download the template to see the "
            "column names."
        )
    missing = [c for c in REQUIRED_COLUMNS if c not in headers]
    if missing:
        raise ImportFileError(f"Missing required column(s): {', '.join(missing)}")


def _convert(f: SpecField, value: str) -> tuple[object, str | None]:
    if f.type in ("number", "integer"):
        if not _NUMBER.match(value):
            return None, f"{f.key}: '{value[:40]}' is not a number (use . for decimals, no commas)"
        num = float(value)
        if f.type == "integer":
            if not num.is_integer():
                return None, f"{f.key}: must be a whole number"
            return int(num), None
        return num, None
    if f.type == "boolean":
        low = value.lower()
        if low in _TRUE:
            return True, None
        if low in _FALSE:
            return False, None
        return None, f"{f.key}: use yes or no"
    if f.type == "enum":
        key = normalize_header_value(value)
        if key in f.choices:
            return key, None
        return None, f"{f.key}: must be one of {', '.join(f.choices)}"
    return value, None


def normalize_header_value(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")


@dataclass
class Checked:
    row_number: int
    raw: dict[str, str]
    status: str
    data: dict[str, Any] | None
    errors: list[str] = field(default_factory=list)
    duplicate_of_product_id: uuid.UUID | None = None
    duplicate_of_row: int | None = None


@dataclass
class Lookup:
    """What validation needs from the database, loaded once per import."""

    categories: dict[str, uuid.UUID]
    manufacturers: dict[str, uuid.UUID]  # normalized name -> id (own and global)
    by_mpn: dict[tuple[uuid.UUID, str], uuid.UUID]  # own products
    by_sku: dict[str, uuid.UUID]  # own products

    @classmethod
    def load(cls, db: Session, organization_id: uuid.UUID) -> "Lookup":
        cats = {
            code: cid
            for code, cid in db.execute(
                select(ProductCategory.code, ProductCategory.id).where(
                    ProductCategory.is_active.is_(True)
                )
            ).all()
        }
        mans: dict[str, uuid.UUID] = {}
        rows = db.execute(
            select(
                Manufacturer.normalized_name, Manufacturer.id, Manufacturer.owner_organization_id
            )
            .where(
                Manufacturer.status == "active",
                or_(
                    Manufacturer.owner_organization_id == organization_id,
                    Manufacturer.owner_organization_id.is_(None),
                ),
            )
            .order_by(Manufacturer.owner_organization_id.nulls_last())
        ).all()
        for norm, mid, _owner in rows:
            mans.setdefault(norm, mid)  # the organization's own record wins over a global one
        by_mpn: dict[tuple[uuid.UUID, str], uuid.UUID] = {}
        by_sku: dict[str, uuid.UUID] = {}
        prods = db.execute(
            select(Product.id, Product.manufacturer_id, Product.normalized_mpn, Product.sku).where(
                Product.owner_organization_id == organization_id
            )
        ).all()
        for pid, man, mpn, sku in prods:
            if man is not None and mpn:
                by_mpn[(man, mpn)] = pid
            if sku:
                by_sku[sku] = pid
        return cls(cats, mans, by_mpn, by_sku)


def check_row(row_number: int, raw: dict[str, str], lk: Lookup) -> Checked:
    errors: list[str] = []
    v = {k: raw.get(k, "") for k in IDENTITY_COLUMNS}

    cat_code = normalize_header_value(v["category"])
    if not cat_code:
        errors.append("category: required")
    elif cat_code not in lk.categories:
        errors.append(f"category: '{v['category'][:40]}' is not a known category")
    if not v["model"]:
        errors.append("model: required")
    for key, limit in _MAX_LEN.items():
        if len(v[key]) > limit:
            errors.append(f"{key}: at most {limit} characters")
    v["country_of_origin"] = v["country_of_origin"].upper()
    for key, (pattern, msg) in _PATTERNS.items():
        if v[key] and not pattern.match(v[key]):
            errors.append(f"{key}: {msg}")
    mpn_norm = normalize_mpn(v["mpn"]) if v["mpn"] else None
    if v["mpn"] and not v["manufacturer"]:
        errors.append("mpn: a part number needs a manufacturer")
    if v["mpn"] and not mpn_norm:
        errors.append("mpn: must contain letters or digits")
    man_norm = normalize_name(v["manufacturer"]) if v["manufacturer"] else None
    if v["manufacturer"] and not man_norm:
        errors.append("manufacturer: must contain letters or digits")

    spec_in: dict[str, Any] = {}
    if cat_code in lk.categories:
        defs = {f.key: f for f in fields_for(cat_code)}
        for key, value in raw.items():
            if key in IDENTITY_COLUMNS or not value:
                continue
            f = defs.get(key)
            if f is None:
                errors.append(f"{key}: not a field for {cat_code}")
                continue
            converted, err = _convert(f, value)
            if err:
                errors.append(err)
            else:
                spec_in[key] = converted
    spec, spec_errors = validate_spec(cat_code, spec_in) if cat_code in lk.categories else ({}, [])
    errors += spec_errors
    if errors:
        return Checked(row_number, raw, "error", None, errors)

    man_id = lk.manufacturers.get(man_norm) if man_norm else None
    data: dict[str, Any] = {
        "category_code": cat_code,
        "manufacturer_name": v["manufacturer"] or None,
        "manufacturer_normalized": man_norm,
        "manufacturer_id": str(man_id) if man_id else None,
        "model": v["model"],
        "mpn": v["mpn"] or None,
        "normalized_mpn": mpn_norm,
        "sku": v["sku"] or None,
        "gtin": v["gtin"] or None,
        "hsn_code": v["hsn_code"] or None,
        "country_of_origin": v["country_of_origin"] or None,
        "source_reference": v["source_reference"] or None,
        "specification": spec,
    }
    checked = Checked(row_number, raw, "valid", data)
    if man_id and mpn_norm and (man_id, mpn_norm) in lk.by_mpn:
        checked.status = "duplicate"
        checked.duplicate_of_product_id = lk.by_mpn[(man_id, mpn_norm)]
    elif data["sku"] and data["sku"] in lk.by_sku:
        checked.status = "duplicate"
        checked.duplicate_of_product_id = lk.by_sku[data["sku"]]
    return checked


def check_rows(rows: list[Row], lk: Lookup) -> list[Checked]:
    """Validate every row, then mark repeats inside the file (the first one is kept)."""
    out = [check_row(n, raw, lk) for n, raw in rows]
    seen_mpn: dict[tuple[str, str], int] = {}
    seen_sku: dict[str, int] = {}
    for c in out:
        if c.status != "valid" or c.data is None:
            continue
        mpn_key = (
            (c.data["manufacturer_normalized"], c.data["normalized_mpn"])
            if c.data["normalized_mpn"]
            else None
        )
        sku = c.data["sku"]
        first = (seen_mpn.get(mpn_key) if mpn_key else None) or (seen_sku.get(sku) if sku else None)
        if first is not None:
            c.status = "duplicate"
            c.duplicate_of_row = first
            continue
        if mpn_key:
            seen_mpn[mpn_key] = c.row_number
        if sku:
            seen_sku[sku] = c.row_number
    return out
