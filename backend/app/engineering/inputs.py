"""Turn catalogue datasheets and the revision's design into engine inputs.

Only approved (or retired) datasheet versions are used. A value the datasheet does not give stays
None, and the engine reports it as missing; nothing is filled in here.
"""

import uuid
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.errors import AppError
from app.catalogue.visibility import product_visible
from app.db.models import Manufacturer, Product, ProductCategory, SpecVersion
from engine.model import InverterData, ModuleData

INVERTER_CATEGORIES = ("string_inverter", "hybrid_inverter")
USABLE = ("approved", "retired")


def _dec(spec: dict[str, Any], key: str) -> Decimal | None:
    v = spec.get(key)
    if v is None or isinstance(v, bool):
        return None
    try:
        return Decimal(str(v))
    except (InvalidOperation, ValueError):
        return None


def _int(spec: dict[str, Any], key: str) -> int | None:
    v = spec.get(key)
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def load_spec(
    db: Session, org_id: uuid.UUID, product_id: uuid.UUID, version_id: uuid.UUID
) -> tuple[str, str, SpecVersion]:
    row = db.execute(
        select(Product, ProductCategory.code, Manufacturer.name, SpecVersion)
        .join(ProductCategory, ProductCategory.id == Product.category_id)
        .outerjoin(Manufacturer, Manufacturer.id == Product.manufacturer_id)
        .join(SpecVersion, SpecVersion.product_id == Product.id)
        .where(
            Product.id == product_id,
            SpecVersion.id == version_id,
            product_visible(org_id),
        )
    ).first()
    if row is None:
        raise AppError(422, "unknown_product", "That product is not in your catalogue")
    product, category, maker, version = row
    if version.status not in USABLE:
        raise AppError(
            422, "spec_not_approved", "Only approved datasheet versions can be used in checks"
        )
    name = " ".join(x for x in (maker, product.model) if x) + f" (v{version.version_number})"
    return category, name, version


def module_data(
    name: str, product_id: str | None, version_id: str | None, spec: dict[str, Any]
) -> ModuleData:
    return ModuleData(
        name=name,
        product_id=product_id,
        spec_version_id=version_id,
        voc_v=_dec(spec, "voc_v"),
        isc_a=_dec(spec, "isc_a"),
        vmp_v=_dec(spec, "vmp_v"),
        imp_a=_dec(spec, "imp_a"),
        max_system_voltage_v=_dec(spec, "max_system_voltage_v"),
        temp_coeff_voc_pct_per_c=_dec(spec, "temp_coeff_voc_pct_per_c"),
        temp_coeff_isc_pct_per_c=_dec(spec, "temp_coeff_isc_pct_per_c"),
        temp_coeff_vmp_pct_per_c=_dec(spec, "temp_coeff_vmp_pct_per_c"),
        temp_coeff_pmax_pct_per_c=_dec(spec, "temp_coeff_pmax_pct_per_c"),
        pmax_w=_dec(spec, "pmax_w"),
        bifacial=spec.get("bifacial") if isinstance(spec.get("bifacial"), bool) else None,
    )


def inverter_data(
    name: str, product_id: str, version_id: str, spec: dict[str, Any]
) -> InverterData:
    return InverterData(
        name=name,
        product_id=product_id,
        spec_version_id=version_id,
        max_dc_voltage_v=_dec(spec, "max_dc_voltage_v"),
        mppt_voltage_min_v=_dec(spec, "mppt_voltage_min_v"),
        mppt_voltage_max_v=_dec(spec, "mppt_voltage_max_v"),
        mppt_count=_int(spec, "mppt_count"),
        strings_per_mppt=_int(spec, "strings_per_mppt"),
        max_input_current_per_mppt_a=_dec(spec, "max_input_current_per_mppt_a"),
        max_short_circuit_current_per_mppt_a=_dec(spec, "max_short_circuit_current_per_mppt_a"),
        rated_ac_power_kw=_dec(spec, "rated_ac_power_kw"),
    )
