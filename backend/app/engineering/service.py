"""Run a string check for a project revision and record it. Used by the API and the batch job."""

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.api.errors import AppError
from app.db.models import CalculationRun, ProjectRevision
from app.design.analysis import analyse
from app.design.router import load_design
from app.engineering.inputs import INVERTER_CATEGORIES, inverter_data, load_spec, module_data
from app.engineering.schemas import StringCheckIn
from engine.model import Conditions, MpptInput, StringCheckInput
from engine.strings import check_strings, result_dict


def build_input(
    db: Session, org_id: uuid.UUID, r: ProjectRevision, body: StringCheckIn
) -> StringCheckInput:
    design = load_design(r)
    m = design.module
    if m is None:
        raise AppError(422, "module_missing", "Choose a module in the roof layout first")
    if m.product_id is not None and m.spec_version_id is not None:
        _, mname, mver = load_spec(db, org_id, m.product_id, m.spec_version_id)
        module = module_data(mname, str(m.product_id), str(m.spec_version_id), mver.specification)
    else:
        # A generic size has no electrical data, so every check that needs it is incomplete.
        module = module_data(m.name or "Generic module", None, None, {})
    category, iname, iver = load_spec(
        db, org_id, body.inverter_product_id, body.inverter_spec_version_id
    )
    if category not in INVERTER_CATEGORIES:
        raise AppError(
            422, "not_an_inverter", "The chosen product is not a string or hybrid inverter"
        )
    inverter = inverter_data(
        iname, str(body.inverter_product_id), str(body.inverter_spec_version_id), iver.specification
    )
    count = analyse(design).module_count
    return StringCheckInput(
        method=body.method,
        module=module,
        inverter=inverter,
        inverter_count=body.inverter_count,
        mppts=tuple(MpptInput(x.mppt, x.modules_per_string, x.strings) for x in body.mppts),
        conditions=Conditions(
            body.conditions.min_cell_temp_c, body.conditions.max_cell_temp_c, body.conditions.note
        ),
        layout_module_count=count or None,
    )


def run_string_check(
    db: Session,
    org_id: uuid.UUID,
    r: ProjectRevision,
    body: StringCheckIn,
    actor: uuid.UUID | None,
    origin: str = "api",
    rerun_of: uuid.UUID | None = None,
) -> CalculationRun:
    inp = build_input(db, org_id, r, body)
    res = result_dict(check_strings(inp))
    run = CalculationRun(
        organization_id=org_id,
        project_revision_id=r.id,
        calculation_type="string_check",
        engine_version=res["engine_version"],
        ruleset_id=res["ruleset_id"],
        ruleset_version=res["ruleset_version"],
        method=inp.method,
        status=res["status"],
        request=body.model_dump(mode="json"),
        input_snapshot=res["normalized_input"],
        output_snapshot=res["outputs"],
        findings=res["findings"],
        assumptions=res["assumptions"],
        origin=origin,
        rerun_of=rerun_of,
        created_by=actor,
    )
    db.add(run)
    db.flush()
    return run


def inverter_name(run: CalculationRun) -> Any:
    inv = run.input_snapshot.get("inverter") if isinstance(run.input_snapshot, dict) else None
    return inv.get("name") if isinstance(inv, dict) else None
