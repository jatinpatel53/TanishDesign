# Gate E handoff: Phase 6, BOM and documents

Status: **accepted by the owner on 30 Nov 2026** (installed on the PC: 202 tests, 78 smoke checks). Nothing was created or changed on Google Cloud.

## 1. Scope completed
| Requirement (prompts/06) | Where |
|---|---|
| BOM generated from a revision and its engineering result | `POST .../revisions/{n}/boms`: module line from the roof layout, inverter line from the newest string check of that revision |
| Each line stores product, exact approved spec version, quantity, unit, provenance | `bom_lines` (migration 0011); provenance names the layout or the check run |
| Pricing from a regional supplier offer, alternatives and timestamps shown | cheapest current offer in the BOM's currency and region picked to start; `GET .../lines/{id}/offers` lists every offer with dates, lead time, availability |
| Pricing from TSD inventory | **Not available**: there is no inventory module yet (see §7). Typed prices with a reference are allowed instead |
| Snapshot unit price, currency, tax inputs, converted totals at release | `bom_price_snapshots` per line; `bom_headers.totals`; tax and exchange rates are never assumed |
| Proposal PDF and BOM PDF/XLSX in private GCS, served by signed URL | `app/documents/` (reportlab, openpyxl); objects never overwritten; `.../download` returns a short-lived signed URL |
| Made in the `tsdc-export` job or a handler for small files | rendered in the request (files are 3–10 KB); `render_document()` is shared so the job can call it later |
| Released BOMs and documents immutable | database triggers on headers, lines, snapshots and `documents`; tested |
| Every product approved and compatible | release blocks on unapproved datasheets, layout/module mismatch, missing, failed or stale string check, inverter mismatch, missing prices, rates or non-current offers |
| Later catalogue or price changes don't alter released BOMs or documents | `test_generate_price_and_release` (offer replaced, new datasheet approved) and `test_documents` (price and branding changed; file bytes and hash unchanged) |

## 2. Files
- Backend: `migrations/versions/0011_boms.py`, `0012_documents.py`; `app/boms/` (schemas, service, router);
  `app/documents/` (data, render, router); `app/db/models.py`; `app/audit/service.py` (6 actions);
  `app/storage/` (`branding_logo` purpose, `write()` that never overwrites); `pyproject.toml` (reportlab).
- Frontend: `app/app/projects/[id]/bom/page.tsx`, `components/boms/BomEditor.tsx`, `lib/boms.ts`,
  `app/app/branding/page.tsx`, `components/branding/BrandingForm.tsx`, project page card, "Branding" in the menu
  for owners and admins.
- Tests: `tests/test_boms.py`, `tests/test_documents.py`; `scripts/smoke.py` (4 new checks).
- Docs: `docs/API_CONVENTIONS.md` (BOMs, documents, branding), `docs/DATABASE_AND_DATA_MODEL.md`,
  `roadmap/GCP_BUILD_PLAN.md`.

## 3. Database
Migrations `0011` (BOM columns, checks, one-draft index) and `0012` (`documents`, branding logo, stored file
purpose). Tested up, down and up again. Head is `0012`; `/readyz` reports it.

## 4. API and screens
- BOM: build, list, read, edit, delete draft, add/edit/remove lines, tax for all lines, offers per line, release,
  new version (copy). Documents: make, list, download. Branding: read, save. Full list in `API_CONVENTIONS.md`.
- Screens: Project → "Open bill of materials" (`/app/projects/{id}/bom?revision=n`); Organization → Branding.

## 5. Tests
- `pytest -q`: 200 passed, 1 skipped (5 new: 3 BOM, 2 documents).
- `ruff check .`, `ruff format --check .`, `mypy app engine`: clean.
- `npx tsc --noEmit`, `npx eslint src scripts`, `npm run test:geometry`, `npm run build`: clean.
- `scripts/smoke.py`: 78 checks pass.
- Browser run (Chrome): build BOM, offers and alternatives, tax for all lines, release, proposal, BOM PDF and Excel
  made and downloaded, new version, history, branding with logo upload, mobile; no console errors.
  Example: 20 × 550 W modules and a 10 kW inverter, 12 % tax → INR 3,09,880.00.

## 6. Security and tenant isolation
Writers change BOMs and make documents; viewers read only (403 tested); branding is owner/admin only. Another
organization gets 404 for the project, BOMs and documents, and cannot use our products or offers. Files are
private objects under `org/{org}/documents/`, reached only by signed URL. Excel cells are guarded against
formula injection. The logo must be a verified PNG or JPEG. BOM creation, lines added or removed, release, each
document and branding changes are audited without personal data.

## 7. Known limits and risks
- **No TSD inventory price source** yet (no inventory module). Prices come from supplier offers or typed prices.
- **Tax rates are typed per line.** No GST rate table is assumed; someone must check the rate for each item.
- The BOM covers modules and inverters derived from the design, plus any catalogue item added by hand. Structure,
  cables, protection and earthing are not derived (no algorithms for them yet).
- The string check ruleset is still a draft awaiting engineer review (Gate D); the proposal says the check is a
  design aid, not a certificate.
- PDFs use the built-in Helvetica font, so amounts show "INR" rather than ₹, and only Latin text prints correctly.
- The `tsdc-export` Cloud Run Job and Cloud Tasks are not created (they need hosting approval).
- The local storage emulator ignores the download filename; real Cloud Storage uses it.

## 8. Manual steps
On the PC: apply the patch, then `docker compose up -d --build` (new Python dependency: reportlab). The API runs
migrations 0011 and 0012 on start.

## 9. Gate E checklist
- [x] BOM from revision and engineering result, with exact datasheet versions and provenance
- [x] Supplier offer pricing with alternatives and dates; typed prices with reference
- [ ] TSD inventory pricing (waits for the inventory module)
- [x] Release snapshots; later price or catalogue changes don't change released BOMs or documents (tested)
- [x] Proposal PDF, BOM PDF and Excel in private storage, signed downloads
- [x] Database-level immutability for released BOMs and documents
- [x] Owner review of the screens and the sample proposal (accepted 30 Nov 2026)

## 10. Commits and next phase
Local commits: step 6.1–6.3, step 6.4/6.5. Phase 7 (billing and entitlements) needs Gate E accepted and a choice
of payment provider.
