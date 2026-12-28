import type { components } from "../api/schema";

/**
 * The parts of a business an owner can share with our support team (D-195). The codes and names are the server's
 * (platform_common/support_access.py), which checks them on every request; this list only draws the choices, the menu and
 * what the owner is told. A test reads the server's file, so the two cannot drift apart.
 */
export type SupportSection = components["schemas"]["SectionsIn"]["sections"][number];

export const SUPPORT_SECTIONS: { value: SupportSection; label: string; what: string; path: string }[] = [
  { value: "customers", label: "Customers", what: "Names, GSTINs, addresses and credit days", path: "/customers" },
  { value: "products", label: "Products and stock", what: "Products, prices, GST rates and stock", path: "/products" },
  { value: "invoices", label: "Sales invoices", what: "Issued invoices and notes, drafts, payments and money owed", path: "/documents" },
  { value: "purchases", label: "Purchase invoices", what: "Bills and notes from your suppliers, and GSTR-2B matching", path: "/purchases" },
  { value: "uploads", label: "Uploaded reports", what: "Marketplace reports and sales invoices you uploaded", path: "/uploads" },
  { value: "returns", label: "GST filing", what: "Due dates, GSTR-1, the GSTR-3B worksheet and period files", path: "/filing" },
  { value: "settings", label: "Business settings", what: "Business details, filing frequency, marketplaces and invoice settings", path: "/settings" },
];

/** "Customers and Sales invoices": the sections' names in a sentence, in the list's own order. */
export function sectionNames(sections: readonly string[]): string {
  const names = SUPPORT_SECTIONS.filter((s) => sections.includes(s.value)).map((s) => s.label);
  return names.length < 2 ? (names[0] ?? "") : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}
