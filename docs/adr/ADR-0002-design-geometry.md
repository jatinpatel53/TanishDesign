# ADR-0002 — Roof layout geometry for the 2D design studio

- **Status:** Proposed (built in Phase 4.1; the product owner confirms at the Gate C review)
- **Partly resolves:** Open Decisions Register #2 (first supported roof geometry types and unit conventions)

## Context
Phase 4 needs a roof layout that the editor can draw, the server can check, and a released revision can
reproduce exactly. The engineering engine (Phase 5) will read the same geometry.

## Decision
- **Frame and units.** Plan view, metres, a local frame per project: x to the right (east), y down the
  screen (south). Coordinates are rounded to the millimetre on input and stored as JSON numbers.
- **Supported shapes.** A roof is a simple polygon (3 to 64 vertices, no self-crossing). Flat and pitched
  roofs are drawn as their plan outline; tilt and azimuth are stored per roof for the engine.
  Obstacles (vent, water tank, skylight, staircase, parapet, shade, other) are simple polygons with a
  clearance distance. Curved roofs, holes inside roofs and 3D roof modelling are out of scope for now.
- **Setback.** Each roof has a fire-access setback. It has **no default**: modules cannot be checked until a
  designer sets it, because it is a local safety rule.
- **Modules.** One module type per design (length, width, optional power). Each roof has a layout frame
  (orientation, rotation angle, row and column gaps); a module is the top-left corner of its rectangle in
  that frame.
- **Rules.** A module must lie inside the roof, keep the setback from every roof edge, not touch any
  obstacle, keep each obstacle's clearance, and not overlap another module. Distances are measured
  between boundaries with a 1e-6 m tolerance.
- **Storage.** The design document (schema_version 1) lives in `project_revisions.design_data`, so it is
  versioned, copied into new revisions, and frozen on release by the existing trigger. No separate
  roof tables yet: the document is always read and written whole.
- **Two implementations, one test file.** The server (`backend/app/design/geometry.py`) is the authority;
  the editor has a TypeScript twin (`frontend/src/lib/geometry.ts`) for instant feedback. Both run
  `backend/tests/fixtures/geometry_cases.json` in CI.
- **Saving never loses work.** A layout that breaks a rule still saves; the problems are returned as
  issues and block sending the revision to engineering review.
- **Site imagery (added 2026-12).** An optional `basemap` in the document puts imagery under the
  plan: a satellite pin (latitude, longitude and the plan point it sits on) or an uploaded site photo
  (file, ground width, aspect, rotation). It does not affect the checks. Satellite tiles are never
  stored; ground scale is taken on the WGS84 ellipsoid at the pin. See `operations/SITE_IMAGERY.md`.

## Consequences
- Plan-view areas of pitched roofs are smaller than the true roof surface; the engine applies the tilt.
- If roofs later need querying across projects, a reporting table can be filled from the documents.
- Adding shapes (holes, arcs) means a schema_version 2 and new shared test vectors.
