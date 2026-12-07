import { formatDate } from "../../format/dates";
import { formatRupees } from "../../format/money";

/**
 * Send an issued document to the customer (#614). Kartaa sends nothing and stores no contact: these build the message and
 * the links that open WhatsApp (wa.me) or the seller's own mail app (mailto:) with it typed in. The PDF is downloaded to
 * the seller's device beside it, for them to attach.
 */
export type ShareDoc = { kind: string; doc_number: string; doc_date: string; doc_total: string; buyer: string | null; business: string };

const WHAT: Record<string, string> = { invoice: "Invoice", credit_note: "Credit note", debit_note: "Debit note" };

export function shareSubject(d: ShareDoc): string {
  return `${WHAT[d.kind] ?? "Invoice"} ${d.doc_number} from ${d.business}`;
}

export function shareText(d: ShareDoc, upiId?: string | null): string {
  const what = (WHAT[d.kind] ?? "Invoice").toLowerCase();
  const pay = d.kind === "invoice" && upiId ? ` You can pay by UPI to ${upiId}.` : "";
  return [
    `Namaste${d.buyer ? ` ${d.buyer}` : ""},`,
    `Please find attached ${what} ${d.doc_number} dated ${formatDate(d.doc_date)} for ${formatRupees(d.doc_total)} from ${d.business}.${pay}`,
    "Thank you.",
  ].join("\n");
}

/** A plain email address, or null. The mail app checks it again; this only catches a typing slip before it opens. */
export function emailAddress(raw: string): string | null {
  const s = raw.trim();
  return /^[^\s@,;<>"]+@[^\s@,;<>"]+\.[^\s@,;<>"]+$/.test(s) ? s : null;
}

/** mailto:<address>?subject=...&body=..., or mailto:?subject=... to pick the address in the mail app. */
export function mailLink(subject: string, body: string, address: string | null): string {
  const q = `subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
  return `mailto:${address ? encodeURIComponent(address).replace(/%40/g, "@") : ""}?${q}`;
}
