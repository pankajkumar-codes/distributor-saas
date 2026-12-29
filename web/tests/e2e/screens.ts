import { expect, type Page } from "@playwright/test";

// The signed-in screens of the app and the data they need, for the checks that open every one of them: axe
// (a11y-sweep.spec.ts) and the phone against the computer (phone-parity.spec.ts). Add a new screen here.

async function bearer(page: Page): Promise<string> {
  const req = page.waitForRequest((r) => r.url().includes("/api/v1/") && !!r.headers()["authorization"]);
  await page.reload();
  return (await req).headers()["authorization"];
}

export type Seeded = { customer: string; product: string; invoice: string; note: string; draft: string; gstr1: string; gstr3b: string; request: string };

export async function seed(page: Page, businessId: string): Promise<Seeded> {
  const auth = await bearer(page);
  const call = async (method: "post" | "get", path: string, data?: object, extra: Record<string, string> = {}) => {
    const r = await page.request[method](`/api/v1/b/${businessId}${path}`, { data, headers: { authorization: auth, "Idempotency-Key": crypto.randomUUID(), ...extra } });
    expect(r.ok(), `${method} ${path}: ${await r.text()}`).toBe(true);
    return r.json();
  };
  const customer = (await call("post", "/customers", { name: "Asha Stores", gstin: "27AABCR5678L1ZR", billing: { line1: "5 MG Road", city: "Pune", pin: "411001", state_code: "27" }, delivery_same_as_billing: true })).id;
  const product = (await call("post", "/products", { code: "SOAP18", name: "Neem soap", hsn: "340111", uqc: "NOS", sale_rate: "100.00", mrp: "118.00", tax_category: "taxable", rate: { rate: "18", valid_from: "2025-09-22" } })).id;
  const lines = [{ product_id: product, quantity: "3" }];
  const d = await call("post", "/drafts", { kind: "invoice", customer_id: customer, lines });
  const invoice = (await call("post", `/drafts/${d.id}/finalize`, undefined, { "If-Match": String(d.version) })).id;
  const credit = await call("get", `/documents/${invoice}/credit`);
  const line = credit.lines[0].original_line_id;
  const note = (await call("post", `/documents/${invoice}/debit-notes`, { reason: "value_too_low", lines: [{ original_line_id: line, taxable: "25" }] })).id;
  await call("post", `/documents/${invoice}/credit-notes`, { reason: "goods_returned", stock_treatment: "restock", lines: [{ original_line_id: line, quantity: "1" }] });
  const draft = (await call("post", "/drafts", { kind: "invoice", customer_id: customer, lines })).id;
  const returns = (await call("get", "/returns")).returns as { form: string; instance_id: string }[];
  const gstr1 = returns.find((r) => r.form === "GSTR1")!.instance_id;
  const gstr3b = returns.find((r) => r.form === "GSTR3B")!.instance_id;
  const request = (await call("post", "/support/requests", { category: "invoices", category_label: "Creating or sending an invoice", subject: "Finalise shows an error", message: "I pressed Finalise and saw an error." })).request.id; // #812
  return { customer, product, invoice, note, draft, gstr1, gstr3b, request };
}

export const screens = (businessId: string, s: Seeded): [string, string][] => {
  const b = `/b/${businessId}`;
  return [
    ["Home", `${b}/home`],
    ["New invoice", `${b}/invoices/new`],
    ["Draft invoice", `${b}/invoices/${s.draft}`],
    ["Draft invoices", `${b}/drafts`],
    ["Issued invoices", `${b}/documents`],
    ["Issued invoice", `${b}/documents/${s.invoice}`],
    ["Debit note by amount", `${b}/documents/${s.note}`],
    ["Adjust invoice", `${b}/documents/${s.invoice}/adjust`],
    ["Money owed", `${b}/receivables`],
    ["Money owed by a customer", `${b}/receivables/${s.customer}`],
    ["Customers", `${b}/customers`],
    ["New customer", `${b}/customers/new`],
    ["Customer", `${b}/customers/${s.customer}`],
    ["Products", `${b}/products`],
    ["New product", `${b}/products/new`],
    ["Product", `${b}/products/${s.product}`],
    ["Import products", `${b}/products/import`],
    ["Purchase invoices", `${b}/purchases`],
    ["Match with GSTR-2B", `${b}/gstr2b`],
    ["Your GST filing", `${b}/filing`],
    ["GSTR-1: checks", `${b}/filing/${s.gstr1}?tab=checks`],
    ["GSTR-1: contents", `${b}/filing/${s.gstr1}?tab=contents`],
    ["GSTR-1: documents issued", `${b}/filing/${s.gstr1}?tab=documents`],
    ["GSTR-1: file", `${b}/filing/${s.gstr1}?tab=file`],
    ["GSTR-1: mark as filed", `${b}/filing/${s.gstr1}?tab=filed`],
    ["GSTR-1 portal guide", `${b}/filing/${s.gstr1}/portal-guide`],
    ["GSTR-3B worksheet", `${b}/filing/${s.gstr3b}/worksheet`],
    ["GSTR-3B portal guide", `${b}/filing/${s.gstr3b}/portal-guide-3b`],
    ["Annual returns", `${b}/annual-returns`],
    ["Annual return for a year", `${b}/annual-returns/2025-26`],
    ["Upload your reports", `${b}/uploads`],
    ["Upload: Amazon", `${b}/uploads/amazon`],
    ["Upload: own invoices", `${b}/uploads/own-invoices`],
    ["PDFs against the Excel sheet", `${b}/uploads/crosscheck`],
    ["File from own invoices", `${b}/file-period`],
    ["Monthly and quarterly files", `${b}/period-files`],
    ["Business setup", `${b}/settings`],
    ["Invoice numbering", `${b}/settings/numbering`],
    ["Invoicing setting", `${b}/settings/invoicing`],
    ["Round off", `${b}/settings/round-off`],
    ["Stock setting", `${b}/settings/stock`],
    ["Payments setting", `${b}/settings/payments`],
    ["Invoice signature", `${b}/settings/signature`],
    ["Invoice logo", `${b}/settings/logo`],
    ["Your data", `${b}/settings/data`],
    ["Close this business", `${b}/settings/close`],
    ["Email reminders", `${b}/settings/reminders`],
    ["Tips and offers", `${b}/settings/tips`],
    ["Delete my login", `${b}/settings/delete-login`],
    ["Invoicing plan", `${b}/settings/plan`],
    ["Your team", `${b}/settings/team`],
    ["Audit log", `${b}/settings/audit`],
    ["Two-step sign-in", `${b}/settings/security`],
    ["Support access", `${b}/settings/support`],
    ["Marketplaces", `${b}/onboarding/marketplaces`],
    ["Your businesses", `/businesses`],
    ["All businesses", `/clients`],
    ["Add a business", `/onboarding/business`],
    ["Help", `${b}/help`],
    ["Your support requests", `${b}/help/requests`], // #812
    ["Get help with a problem", `${b}/help/requests/new`],
    ["Support request", `${b}/help/requests/${s.request}`],
    ["Help, signed-out frame", `/help`],
  ];
};
