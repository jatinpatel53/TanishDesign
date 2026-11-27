# Claude Code Prompt 05 — Deterministic Solar Engineering Engine

Implement Phase 5 only.

Create a standalone Python engineering package with typed inputs/outputs and no FastAPI/database/UI/Google Cloud dependency. The API calls it synchronously for single runs; batch runs execute in the `tsdc-engine-batch` Cloud Run Job. Implement only reviewed, explicitly scoped grid-tied PV module/inverter string checks:
- catalogue data completeness;
- cold-condition maximum Voc;
- MPPT voltage range checks under explicitly provided temperature assumptions;
- inverter maximum DC voltage/current and MPPT input constraints;
- parallel string constraints where manufacturer data is available.

Every run must record engine version, ruleset version, normalized input snapshot, output snapshot, findings, severity, assumptions and trace/provenance.

Missing critical data => incomplete, never pass. Unsupported jurisdiction/method => explicit unsupported status. No guessed defaults. Do not add cable/protection/earthing algorithms until approved method, standard edition and golden vectors are supplied.

Create boundary tests, golden vectors reviewed by a qualified solar electrical engineer, property tests where useful and regression tests. Do not claim certified compliance. Stop at Gate D.
