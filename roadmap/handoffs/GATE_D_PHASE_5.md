# Gate D handoff: Phase 5, engineering engine

Status: built and tested locally, awaiting owner review and **engineer review of the golden vectors**.
Nothing was created or changed on Google Cloud.

## 1. Scope completed
| Requirement (prompts/05) | Where |
|---|---|
| Standalone engine, typed inputs and outputs, no FastAPI, database, UI or Google Cloud imports | `backend/engine/` (AST test enforces the import ban; `mypy --strict engine`) |
| Catalogue data completeness | findings `DATA-MODULE`, `DATA-INVERTER`, `DATA-SITE` → `incomplete` |
| Cold-condition maximum Voc | `VOC-INV` (inverter max DC voltage), `VOC-MOD` (module max system voltage) |
| MPPT voltage range under explicit temperatures | `MPPT-LOW`, `MPPT-HIGH` |
| Inverter DC voltage, current and MPPT limits | `ISC-MPPT`, `IMP-MPPT`, `CFG-MPPT` |
| Parallel strings where the datasheet gives a limit | `PAR-STRINGS` (warning when the limit is unknown) |
| Every run records engine and ruleset version, normalized inputs, outputs, findings, severity, assumptions, trace | `calculation_runs` row per run; `trace` per finding |
| Missing critical data is incomplete, never pass | tests `test_missing_*`, API test with null temperatures |
| Unsupported method is explicit | status `unsupported`, ruleset `none` |
| No guessed defaults | temperatures must be sent; null is allowed and gives incomplete |
| Single runs synchronous in the API, batch as `tsdc-engine-batch` | `POST .../string-checks`; `python -m app.engineering.batch` |
| No cable, protection or earthing algorithms; no compliance claim | not implemented; the screen and register say it is a design aid |

## 2. Files
- `backend/engine/` (`model.py`, `rulesets.py`, `strings.py`): the engine and its ruleset register.
- `backend/app/engineering/` (`schemas.py`, `inputs.py`, `service.py`, `router.py`, `batch.py`): API, catalogue
  loading, run recording, batch re-run.
- `backend/migrations/versions/0010_calculation_runs.py`, `app/db/models.py`: run columns.
- `backend/app/catalogue/specs.py`: optional module field "Temperature coefficient of Vmp".
- `frontend/src/app/app/projects/[id]/checks/page.tsx`, `components/engineering/StringCheck.tsx`,
  `lib/engineering.ts`, a card on the project page.
- Tests: `tests/test_engine.py`, `tests/test_engineering.py`, `tests/fixtures/engine_golden.json`.
- Packaging: `pyproject.toml`, `Dockerfile`, `docker-compose.yml`, CI and CLAUDE.md type-check `engine`.
- Docs: `docs/ENGINEERING_RULES.md` §7 (ruleset register), `docs/API_CONVENTIONS.md`, `roadmap/GCP_BUILD_PLAN.md`.

## 3. Database
Migration `0010` extends the existing append-only `calculation_runs` table (calculation type, ruleset id,
method, assumptions, request, origin, rerun_of). Head is `0010`; `/readyz` reports it.

## 4. API and screens
- `POST /api/v1/projects/{id}/revisions/{n}/string-checks`, `GET /api/v1/projects/{id}/string-checks`,
  `GET /api/v1/projects/{id}/string-checks/{run_id}`.
- Screen: Project → "Open string check" (`/app/projects/{id}/checks?revision=n`).

## 5. Tests
- `pytest -q`: 195 passed, 1 skipped (includes 16 engine tests and 5 API tests).
- `ruff check .`, `ruff format --check .`, `mypy app engine`, `mypy --strict engine`: clean.
- `npx tsc --noEmit`, `npx eslint src scripts`, `npm run test:geometry`, `npm run build`: clean.
- `scripts/smoke.py`: all checks pass, including the two new string check checks.
- Browser run (Chrome): pass, fail (22 modules per string, Voc 1152.31 V > 1100 V) and incomplete (no minimum
  temperature) runs, history, reload, mobile; no console errors.

## 6. Security and tenant isolation
Writers run checks, viewers read only (403 tested). Another organization gets 404 for the project and runs, and
422 for our private inverter. Runs are append-only at the database level (UPDATE and DELETE rejected, tested).
Request bodies reject unknown fields. Each run and each batch re-run is audited.

## 7. Known limits and risks
- **The ruleset is a draft.** The golden vectors were worked by hand by Claude and are not yet reviewed by a
  qualified solar electrical engineer. Do not rely on results for real designs until that review is done.
- Temperatures are cell temperatures typed per run; there is no site climate data source yet.
- One MPPT layout is repeated on every inverter; mixed inverters per project are not modelled.
- Bifacial rear-side gain is not modelled (warning only).
- The Cloud Tasks dispatcher and the `tsdc-engine-batch` Cloud Run Job are not created (they need hosting approval).

## 8. Manual steps
On the PC: apply the patch, then `docker compose up -d --build` (the image must now include `backend/engine`).
The API container runs migration 0010 on start as before.

## 9. Gate D checklist
- [x] Engine isolated from frameworks and cloud (test + type check)
- [x] Missing data never passes; unsupported is explicit
- [x] Every run reproducible from its saved input and versions
- [x] Boundary, golden, property and regression tests
- [ ] **Golden vectors G1–G6 reviewed and signed by a qualified engineer**
- [ ] Owner review of the screen and results

## 10. Commits and next phase
Local commits: step 5.1/5.2, 5.3, 5.4. Phase 6 (BOM and documents) needs: Gate D accepted, and the engineer review
above if BOMs will quote checked designs.
