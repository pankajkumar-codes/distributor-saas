import type { components } from "../../api/schema";
import { formatDateTimeIst } from "../../format/dates";
import { FILE_MAX, fileProblem } from "../../kit/limits";

export type Upload = components["schemas"]["app__modules__imports__api__UploadOut"];
export type Section = components["schemas"]["UploadStartIn"]["section"];

const PLATFORM_TYPES = [".csv", ".xlsx", ".zip", ".pdf"]; // a PDF only to say what it is, such as a fee invoice (#905)

/**
 * The sections offered in M3, with the file types each one takes (the server's `ALLOWED` list;
 * the server's answer is still the one that counts). The PDF section arrives with the PDF reader
 * (R1-M6, decision D2).
 */
export const SECTIONS: { id: Section; label: string; hint: string; types: string[]; typeWords: string }[] = [
  { id: "amazon", label: "Amazon", hint: "Your monthly Merchant Tax Report files, B2C and B2B (CSV, or a zip of them). Its Ready-to-File GSTR-1 workbook is optional: we compare it with your sales.", types: PLATFORM_TYPES, typeWords: "a CSV, Excel, zip or PDF file" },
  { id: "flipkart", label: "Flipkart", hint: "Your Sales Report workbook for the month (Excel). Its GSTR Return Report is optional: we compare it with your sales.", types: PLATFORM_TYPES, typeWords: "a CSV, Excel, zip or PDF file" },
  { id: "meesho", label: "Meesho", hint: "Your monthly GST report (the zip from the Supplier Panel, or the Excel files in it), and the TAX_INVOICE zip: its invoice numbers fill Documents issued.", types: PLATFORM_TYPES, typeWords: "a CSV, Excel, zip or PDF file" },
  { id: "own_invoices_excel", label: "Your own sales invoices", hint: "An Excel sheet of the invoices you issued, the invoice PDFs, or both. You can add several files at once.", types: [".csv", ".xlsx", ".pdf"], typeWords: "a CSV, Excel or PDF file" },
];

/** The own-invoices card takes both kinds; each file goes to the reader for its type. A zip of PDFs waits for the server. */
export const OWN_INVOICE_TYPES = [".csv", ".xlsx", ".pdf"];
export const ownInvoiceSection = (name: string): Section => (name.toLowerCase().endsWith(".pdf") ? "own_invoices_pdf" : "own_invoices_excel");
export function ownInvoiceProblem(file: File): string | undefined {
  return fileProblem(file, { maxBytes: FILE_MAX.file, endings: OWN_INVOICE_TYPES, typeWords: "a CSV, Excel or PDF file" });
}

type Choice = (typeof SECTIONS)[number];

/** Which answer at setup ("Where you sell") each section belongs to. */
const CHANNEL_OF = { amazon: "amazon", flipkart: "flipkart", meesho: "meesho", own_invoices_excel: "own_invoices" } as const;

/** The sections for the places the business said it sells; a platform it didn't choose is not offered. */
export const sectionsFor = (channels: Record<(typeof CHANNEL_OF)[keyof typeof CHANNEL_OF], boolean>) =>
  SECTIONS.filter((s) => s.id in CHANNEL_OF && channels[CHANNEL_OF[s.id as keyof typeof CHANNEL_OF]]);

// What the file picker offers. The server decides what it accepts and says why when it doesn't,
// so this only spares a pointless round trip. Size is left to the server: its limit is data.
export const acceptFor = (section: Choice) => section.types.join(",");

export function wrongType(section: Choice, name: string): boolean {
  const lower = name.toLowerCase();
  return !section.types.some((ext) => lower.endsWith(ext));
}

/** An upload stops changing once it is one of these; the parse job settles every upload into one. */
const SETTLED = new Set<Upload["status"]>(["parsed", "rejected", "stored", "expired"]);
export const settled = (upload: Upload | undefined) => Boolean(upload && SETTLED.has(upload.status));

/** Every report of this file is in the returns. */
export const inReturns = (u: Upload) => u.status === "parsed" && (u.run_ids?.length ?? 0) > 0 && (u.staged_run_ids?.length ?? 0) === 0;

/**
 * Files the seller has to look at that no return check covers (#937): the newest file of a card when it could not be read,
 * and a zip some of whose files were not used. An older refusal is history once a later file is there.
 */
export function needsLook(uploads: Upload[]): Upload[] {
  const newest = new Map<string, Upload>();
  for (const u of uploads) {
    const at = newest.get(u.section);
    if (!at || u.created_at > at.created_at) newest.set(u.section, u);
  }
  return [...newest.values()].filter((u) => (u.status === "rejected" && !notNeeded(u)) || (u.warnings?.length ?? 0) > 0);
}

/** What a seller reads for each state. A rejection shows the server's own words. */
export function statusText(u: Upload): string {
  switch (u.status) {
    case "pending":
      return "Waiting for the file to arrive.";
    case "received":
    case "parsing":
      if (u.slow) return "This is taking longer than usual. Kartaa keeps trying on its own, and you can also try again now."; // #945
      return "Reading your file. You can leave this page; it keeps going.";
    case "parsed":
      // #903: Meesho's invoice list is read for its document numbers only, so it makes no run.
      if (u.repeat_of) return `This is the same file as ${u.repeat_of.file_name}, added ${formatDateTimeIst(u.repeat_of.created_at)}. Nothing is counted twice.`; // #935
      if (u.note) return u.note; // #910: a marketplace's own GSTR-1 summary, compared and never added
      return u.doc_numbers ? `Read ${u.doc_numbers} invoice and credit-note ${u.doc_numbers === 1 ? "number" : "numbers"}. They fill Documents issued (Table 13) in GSTR-1; the sales themselves come from the sales report, so nothing is counted twice.` : inReturns(u) ? "In your returns." : (u.staged_run_ids?.length ?? 0) > 0 ? "Read. Not in your returns yet." : "Read.";
    case "stored":
      return "Saved, not read yet.";
    case "expired":
      return "This upload expired before it finished. Choose the file again.";
    case "rejected":
      return u.reject_message || "We couldn't read this file.";
    default:
      return "";
  }
}

/**
 * Files a marketplace gives beside its sales report, which the server names for what they are (#853): not a failure, just
 * not needed. The codes are the server's reject reasons.
 */
export const NOT_NEEDED = new Set(["gstr1_summary", "fee_report", "order_invoices_list", "invoice_pdfs_zip", "marketplace_order_invoice", "bill_to_you"]);
export const notNeeded = (u: Upload) => u.status === "rejected" && NOT_NEEDED.has(u.reject_reason ?? "");

/** Files that are not the seller's sales and need nothing on this card fold away together (#946); a bill keeps its button. */
export const foldsAway = (u: Upload) => notNeeded(u) || Boolean(u.repeat_of);

/** The short chip beside a section's name (mock v13): the state of its latest upload, in the server's own status. */
export function statusChip(u: Upload): { label: string; tone: string } {
  if (notNeeded(u) && u.reject_reason === "bill_to_you") return { label: "A purchase bill", tone: "chip-info" }; // #905
  if (notNeeded(u)) return { label: "Not needed", tone: "chip-info" };
  switch (u.status) {
    case "pending":
      return { label: "Waiting", tone: "chip-info" };
    case "parsed":
      return { label: "Read", tone: "chip-ok" };
    case "stored":
      return { label: "Saved", tone: "chip-info" };
    case "rejected":
      return { label: "Not read", tone: "chip-bad" };
    case "expired":
      return { label: "Expired", tone: "chip-warn" };
    default:
      return { label: "Reading", tone: "chip-info" };
  }
}

/**
 * The chip for a whole section: where its files stand now (#937). Files waiting to be added come first, then a newest file
 * that was not read; files refused before the newest one don't count, since they stay in the list for good.
 */
export function sectionChip(uploads: Upload[]): { label: string; tone: string } | null {
  if (uploads.length === 0) return null;
  const counted = uploads.filter((u) => !notNeeded(u)); // a file that is not needed (#853) says nothing about the others
  if (counted.length === 0) return statusChip(uploads[0]);
  if (counted.some((u) => !settled(u))) return { label: "Reading", tone: "chip-info" };
  const waiting = counted.filter((u) => (u.staged_run_ids?.length ?? 0) > 0).length;
  if (waiting > 0) return { label: `${waiting} not in your returns yet`, tone: "chip-warn" };
  // Only the newest was refused: say so, not that nothing was read.
  if (counted[0].status === "rejected" && counted.some((u) => u.status === "parsed")) return { label: "Last file not read", tone: "chip-bad" };
  if (counted[0].status !== "parsed") return statusChip(counted[0]);
  return counted.some(inReturns) ? { label: "In your returns", tone: "chip-ok" } : statusChip(counted[0]);
}
