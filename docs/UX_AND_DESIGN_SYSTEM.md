# UX and Design System Specification

## Product experience
Professional, engineering-oriented, clean white interface. Use a consistent design system with accessible contrast and responsive layouts. Tenant branding changes logo/accent/brand identity without breaking usability or platform operator notices.

## Design system (Phase 3.0)
- Brand: teal `#0f766e` (brand), soft teal surfaces, sun amber `#f59e0b` as the accent and logo colour; slate greys for text.
- Font: Inter with the system font stack as fallback. Cards use rounded-xl corners, a thin slate border and a soft shadow.
- Shared CSS classes in `globals.css`: `btn` (`btn-primary`, `btn-secondary`, `btn-ghost`, `btn-danger`, `btn-sm`), `card`,
  `card-body`, `field-label`, `input`, `hint`, `link`, `data-table`, `alert-error`, `alert-success`, `page-title`,
  `page-subtitle`, `section-title`.
- Shared components in `components/ui`: `Icon` (inline SVG, no icon font), `PageHeader` (title, description, actions,
  back link), `StatCard`, `EmptyState`, `AuthLayout`.
- App shell: fixed sidebar on desktop, drawer on mobile (closes on navigation), top bar with organization, role, user
  initials and sign out. Navigation items appear only for roles that can use them.
- Every list has an empty state that says what to do next; every page has a title and one short description.

## Main navigation
- Dashboard
- Customers
- Sites
- Projects
- Design Studio
- Product Catalogue
- Suppliers & Pricing
- BOM & Proposals
- Inventory (entitled modules)
- Procurement (entitled modules)
- Reports
- Organization Settings
- Platform Admin (Tanish Solar Design only; single designated owner account)

## Key screens
1. Login, registration, invitation acceptance and organization switcher.
2. Dashboard with project status and recent activity.
3. Catalogue search/list with filters, product detail, spec versions, datasheets and approval state.
4. Product editor with typed fields, unit display, source references and validation.
5. Supplier offers and regional pricing.
6. Customer/site forms.
7. Project wizard: system type, country/standards, site, assumptions.
8. 2D design canvas with layers, snapping, dimensions, obstacles and undo/redo.
9. Engineering results panel with pass/warning/fail and traceable rule explanations.
10. BOM with source product version, quantities, price source and alternatives.
11. Proposal/document preview and release history.
12. Tenant settings and branding.
13. Platform admin: tenants, catalogue governance, plans and audit.

## Interaction rules
- Never show an unknown technical value as zero.
- Show unit next to every engineering value.
- Explain why a product is incompatible.
- Show draft/review/approved/retired status clearly.
- Warn before release if any unresolved critical findings remain.
- Autosave drafts with visible save state.
- Use accessible keyboard controls and meaningful empty/error/loading states.
