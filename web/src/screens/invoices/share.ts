import { formatDate } from "../../format/dates";
import { formatRupees } from "../../format/money";

/**
 * Send an issued document to the customer (#614). Kartaa sends nothing and stores no contact: these build the message and
 * the links that open WhatsApp (wa.me) or the seller's own mail app (mailto:) with it typed in. Those links carry only text,
 * so the PDF is downloaded to the seller's device for them to attach. A phone can do better (#793): its share menu takes
 * the PDF itself, with the message.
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

/** The PDF's name in the share menu when the server sent none: INV-26-11-000007.pdf. */
export function pdfFileName(docNumber: string): string {
  return `${docNumber.replace(/[^A-Za-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "invoice"}.pdf`;
}

/**
 * Whether to offer the device's share menu: a phone or tablet whose browser can share a PDF. A computer is left out even
 * when its browser can: its share menu seldom lists WhatsApp, and never WhatsApp Web.
 */
export function canSharePdf(): boolean {
  if (typeof navigator.canShare !== "function" || typeof navigator.share !== "function") return false;
  if (!window.matchMedia?.("(pointer: coarse)").matches) return false;
  return navigator.canShare({ files: [new File([""], "invoice.pdf", { type: "application/pdf" })] });
}

/** Reads the PDF from its one-minute link into a file the share menu can take, named as the server names the download (#978). */
export async function pdfFile(url: string, name: string): Promise<File> {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`the PDF link answered ${r.status}`);
  return new File([await r.blob()], name, { type: "application/pdf" });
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
