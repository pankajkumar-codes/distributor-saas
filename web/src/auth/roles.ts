import type { Membership } from "./landing";
import type { SupportSection } from "./supportSections";

/**
 * Role checks the SPA uses to hide actions a role can't take. The server is the authority and
 * refuses them anyway (docs/PERMISSIONS.md); these only keep read-only roles, such as CA and
 * support view, from seeing buttons that would end in a 404 [Staff 2, #98].
 */
/** Who is looking: a member by role, or our support team by the sections the owner shared (D-195). */
export type Viewer = Pick<Membership, "role" | "support_sections">;
export const isSupport = (v: Pick<Viewer, "role">) => v.role === "support";
const shared = (v: Viewer, section: SupportSection) => isSupport(v) && Boolean(v.support_sections?.includes(section));

const CATALOG_EDITORS = new Set(["owner", "admin", "billing"]); // catalog.edit
const RATE_CONFIRMERS = new Set(["owner", "admin"]); // L3-3, a rule inside catalog.edit

export const canEditCatalog = (role: string) => CATALOG_EDITORS.has(role);
export const canConfirmRates = (role: string) => RATE_CONFIRMERS.has(role);

const DOCUMENT_EDITORS = new Set(["owner", "admin", "billing"]); // documents.create
export const canCreateDocuments = (role: string) => DOCUMENT_EDITORS.has(role);
const DOCUMENT_VIEWERS = new Set(["owner", "admin", "billing", "ca"]); // documents.view (#522)
export const canViewDocuments = (v: Viewer) => DOCUMENT_VIEWERS.has(v.role) || shared(v, "invoices");
export const canViewDrafts = (v: Viewer) => canCreateDocuments(v.role) || shared(v, "invoices"); // the list; a draft opens in its editor

// catalog.view: every role. Support only with the section.
export const canViewCustomers = (v: Viewer) => !isSupport(v) || shared(v, "customers");
export const canViewProducts = (v: Viewer) => !isSupport(v) || shared(v, "products");
export const canViewSettings = (v: Viewer) => !isSupport(v) || shared(v, "settings"); // each settings page has its own rule too

const UPLOADERS = new Set(["owner", "admin"]); // uploads.create
const UPLOAD_VIEWERS = new Set(["owner", "admin", "ca"]); // uploads.view; billing gets a 404
export const canUpload = (role: string) => UPLOADERS.has(role);
export const canViewUploads = (v: Viewer) => UPLOAD_VIEWERS.has(v.role) || shared(v, "uploads");
export const canViewPurchases = (v: Viewer) => UPLOAD_VIEWERS.has(v.role) || shared(v, "purchases"); // uploads.view as well

const RETURN_PREPARERS = new Set(["owner", "admin", "ca"]); // returns.prepare; billing gets a 404
export const canPrepareReturns = (role: string) => RETURN_PREPARERS.has(role);

const RETURN_LOCKERS = new Set(["owner", "admin", "ca"]); // returns.lock: mark filed
// returns.view and reading a return: the same roles, plus support with the GST filing section.
export const canViewReturns = (v: Viewer) => canPrepareReturns(v.role) || shared(v, "returns");

export const canLockReturns = (role: string) => RETURN_LOCKERS.has(role);
export const canUnlockReturns = (role: string) => role === "owner"; // returns.unlock

const PAYMENT_RECORDERS = new Set(["owner", "admin", "billing"]); // documents.mark_paid (#599)
export const canMarkPaid = (role: string) => PAYMENT_RECORDERS.has(role);
export const canEditSettings = (role: string) => role === "owner" || role === "admin"; // settings.edit
