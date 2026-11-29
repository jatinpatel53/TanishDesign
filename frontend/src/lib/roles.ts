// Mirrors the fixed role list in database/INITIAL_SCHEMA.sql (memberships.role).
export const ROLE_LABEL: Record<string, string> = {
  owner: "Owner",
  admin: "Admin",
  engineer: "Designer / Engineer",
  sales: "Sales",
  procurement: "Procurement",
  warehouse: "Warehouse",
  catalogue_editor: "Catalogue editor",
  catalogue_approver: "Catalogue approver",
  viewer: "Viewer",
};

export const ROLES = Object.keys(ROLE_LABEL);
export const MANAGER_ROLES = new Set(["owner", "admin"]);

// Catalogue permissions; mirror EDITORS and APPROVERS in backend/app/catalogue/router.py.
export const CATALOGUE_EDITOR_ROLES = new Set(["owner", "admin", "catalogue_editor"]);
export const CATALOGUE_APPROVER_ROLES = new Set(["owner", "admin", "catalogue_approver"]);

// Suppliers and prices; mirror WRITERS in backend/app/sourcing/router.py. Every member can read.
export const SOURCING_WRITER_ROLES = new Set(["owner", "admin", "procurement"]);

// Customers, sites and projects; mirror WRITERS in backend/app/crm/customers.py. Every member can read.
export const CRM_WRITER_ROLES = new Set(["owner", "admin", "sales", "engineer"]);

// Returning or releasing a project revision; mirrors REVIEWERS in backend/app/crm/projects.py.
export const PROJECT_REVIEWER_ROLES = new Set(["owner", "admin", "engineer"]);
