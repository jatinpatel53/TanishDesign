# Solar Engineering Engine — Rules and Safety Specification

## 1. Non-negotiable principles
- Deterministic calculations only; AI is not the calculation authority.
- Every result includes inputs, units, assumptions, method, source standard/ruleset, engine version and warnings.
- No hidden defaults for safety-critical values.
- Unknown input blocks the relevant calculation or produces an explicit incomplete result; it is never silently treated as zero.
- Use decimal/appropriate numeric precision; document rounding rules.
- Separate design recommendation from engineering approval.
- Standards and jurisdiction support must be explicit; never claim universal compliance.

## 2. Calculation modules and staged delivery
### MVP
- PV module/inverter data validation.
- String sizing for explicitly supported module/inverter combinations.
- Cold-condition maximum string Voc check.
- MPPT operating voltage window check using supported temperature assumptions.
- Maximum DC voltage, input current and parallel-string limits.
- Module layout counts and DC nameplate capacity.
- Basic BOM quantity derivation.

### Phase 2
- Cable sizing and voltage-drop calculations after approved methods, installation conditions and local standards are configured.
- DC/AC protection selection with coordination constraints and approved product data.
- Earthing/bonding and surge protection workflows.
- Hybrid battery sizing, charge/discharge power and voltage compatibility.
- Off-grid energy balance and autonomy calculations.

### Later
- Shading/yield modelling, structural checks and jurisdiction-specific compliance packs.
- Any structural or legal certification remains subject to qualified professional review.

## 3. Input requirements
Each input has: key, value, unit, source, confidence/verification state, applicable jurisdiction and timestamp. Inputs from user, catalogue and defaults must be distinguishable. Defaults must be visible and approved.

## 4. Calculation result contract
A run returns:
- status: pass / warning / fail / incomplete.
- engine_version and ruleset_version.
- normalized inputs.
- outputs with units.
- findings with severity, rule_id, explanation and remediation.
- calculation trace/provenance sufficient to reproduce the result.
- created_at and actor.
No result should claim certification unless a separate approved certification workflow exists.

## 5. Testing
- Unit tests for each equation and boundary.
- Golden test vectors reviewed by a qualified engineer.
- Property-based tests for monotonicity and invariants where appropriate.
- Regression tests for previously released projects.
- Independent review of safety-critical rules before production.
- Tests include extreme temperatures, missing values, boundary voltages, current limits and incompatible product data.

## 6. Governance
Maintain a ruleset register with jurisdiction, standard name/edition, effective date, source URL/document, reviewer, approval date and supported calculation scope. Do not copy standards text beyond permitted licensing.

## 7. Ruleset register
The code copy is `backend/engine/rulesets.py`; every run records the ruleset id and version it used.

| Ruleset | Version | Method | Jurisdiction | Basis | Scope | Review state | Reviewer | Approved |
|---|---|---|---|---|---|---|---|---|
| TSDC-GT-STRING | 1.0.0-draft | `manufacturer_limits` | None: module and inverter datasheet limits only | Linear temperature correction of Voc, Vmp and Isc from STC (25 °C cell) with the datasheet coefficients | Data completeness; cold string Voc vs inverter max DC voltage and module max system voltage; hot and cold string Vmp vs MPPT range; parallel strings per MPPT; MPPT short-circuit current (hot); MPPT operating current | **Awaiting review** | — | — |

Any other method returns status `unsupported`. Not in scope and not implemented: cable sizing, voltage drop,
protection, earthing, surge, battery and off-grid sizing, and any national standard.

### How TSDC-GT-STRING decides
- Temperatures are the minimum and maximum **cell** temperatures entered for the run. There are no defaults; a
  missing one makes the checks that need it `incomplete`.
- `Voc(T) = Voc_stc × (1 + β_Voc/100 × (T − 25))`, the same form for Vmp (coefficient γ_Vmp) and Isc (α_Isc).
  When the datasheet has no Vmp coefficient, the Pmax coefficient is used instead and listed as an assumption.
- String values are module values × modules per string; MPPT currents are module values × parallel strings.
- Severity: exceeding an inverter or module voltage limit, the short-circuit current limit or the parallel string
  limit is `fail`; leaving the MPPT window, exceeding the operating current limit, a wiring count that differs from
  the roof layout and a bifacial module (rear gain not modelled) are `warning`; missing data is `incomplete`.
- Overall status is the worst finding: fail > incomplete > warning > pass.
- Values are Decimal and shown rounded half-up to 0.01; comparisons use the unrounded value.

### Golden vectors
`backend/tests/fixtures/engine_golden.json` holds six cases (G1 to G6) with hand-checkable numbers. They are marked
`awaiting_review`. Before the ruleset leaves draft, a qualified solar electrical engineer must check each case,
record their name and date in the file and in the table above, and the version becomes `1.0.0`.

### Re-runs
Runs are append-only. `python -m app.engineering.batch --organization <uuid> [--dry-run]` (the
`tsdc-engine-batch` Cloud Run Job) repeats the newest run of each revision against the current design and
datasheets, saves the result as a new run with origin `batch` and `rerun_of`, and reports status changes.
