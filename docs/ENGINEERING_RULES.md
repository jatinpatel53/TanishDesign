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
