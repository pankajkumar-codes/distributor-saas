import type { components } from "../../api/schema";
import { formatDateTimeIst } from "../../format/dates";

export type Upload = components["schemas"]["app__modules__imports__api__UploadOut"];
export type Section = components["schemas"]["UploadStartIn"]["section"];

const PLATFORM_TYPES = [".csv", ".xlsx", ".zip", ".pdf"]; // a PDF only to say what it is, such as a fee invoice (#905)

/**
 * The sections offered in M3, with the file types each one takes (the server's `ALLOWED` list;
 * the server's answer is still the one that counts). The PDF section arrives with the PDF reader
 * (R1-M6, decision D2).
 */
export const SECTIONS: { id: Section; label: string; short: string; what: string; hint: string; types: string[]; typeWords: string }[] = [
  { id: "amazon", label: "Amazon", short: "Amazon", what: "Your monthly Merchant Tax Reports, B2C and B2B.", hint: "Your monthly Merchant Tax Report files, B2C and B2B (CSV, or a zip of them). Its Ready-to-File GSTR-1 workbook is optional: we compare it with your sales.", types: PLATFORM_TYPES, typeWords: "a CSV, Excel, zip or PDF file" },
  { id: "flipkart", label: "Flipkart", short: "Flipkart", what: "Your Sales Report for the month.", hint: "Your Sales Report workbook for the month (Excel). Its GSTR Return Report is optional: we compare it with your sales.", types: PLATFORM_TYPES, typeWords: "a CSV, Excel, zip or PDF file" },
  { id: "meesho", label: "Meesho", short: "Meesho", what: "Your monthly GST report and the TAX_INVOICE zip.", hint: "Your monthly GST report (the zip from the Supplier Panel, or the Excel files in it), and the TAX_INVOICE zip: its invoice numbers fill Documents issued.", types: PLATFORM_TYPES, typeWords: "a CSV, Excel, zip or PDF file" },
  { id: "own_invoices_excel", label: "Your own sales invoices", short: "Own invoices", what: "Invoices you made outside Kartaa: PDFs, photos or an Excel sheet.", hint: "An Excel sheet of the invoices you issued, the invoice PDFs or scans of them, or all of these. You can add several files at once.", types: [".csv", ".xlsx", ".pdf"], typeWords: "a CSV, Excel or PDF file" },
];

/** The page each section has (#949): its address under /uploads, and the server sections whose files it lists. */
export const PAGE_OF: Record<Section, string> = { amazon: "amazon", flipkart: "flipkart", meesho: "meesho", own_invoices_excel: "own-invoices", own_invoices_pdf: "own-invoices" };
export const listsOf = (section: Section): Section[] => (section === "own_invoices_excel" ? ["own_invoices_excel", "own_invoices_pdf"] : [section]);
export const uploadsPath = (businessId: string, section?: Section) => `/b/${businessId}/uploads${section ? `/${PAGE_OF[section]}` : ""}`;

/** The own-invoices page takes both kinds; each file goes to the reader for its type. */
export const ownInvoiceSection = (name: string): Section => (name.toLowerCase().endsWith(".pdf") ? "own_invoices_pdf" : "own_invoices_excel");

type Choice = (typeof SECTIONS)[number];

/** Which answer at setup ("Where you sell") each section belongs to. */
const CHANNEL_OF = { amazon: "amazon", flipkart: "flipkart", meesho: "meesho", own_invoices_excel: "own_invoices" } as const;

/** The sections for the places the business said it sells; a platform it didn't choose is not offered. */
export const sectionsFor = (channels: Record<(typeof CHANNEL_OF)[keyof typeof CHANNEL_OF], boolean>) =>
  SECTIONS.filter((s) => s.id in CHANNEL_OF && channels[CHANNEL_OF[s.id as keyof typeof CHANNEL_OF]]);

// What the file picker offers. The server decides what it accepts and says why when it doesn't,
// so this only spares a pointless round trip. Size is left to the server: its limit is data.
export const acceptFor = (section: Choice) => section.types.join(",");

/** An upload stops changing once it is one of these, unless AI is still reading it (#957). */
const SETTLED = new Set<Upload["status"]>(["parsed", "rejected", "stored", "expired"]);
export const settled = (upload: Upload | undefined) => Boolean(upload && SETTLED.has(upload.status) && upload.ai?.state !== "reading");

/** Every report of this file is in the returns. */
export const inReturns = (u: Upload) => u.status === "parsed" && (u.run_ids?.length ?? 0) > 0 && (u.staged_run_ids?.length ?? 0) === 0;

/**
 * Files the seller has to look at that no return check covers (#937): the newest file of a card when it could not be read,
 * and a zip some of whose files were not used. An older refusal is history once a later file is there.
 */
export const needsLook = (uploads: Upload[]): Upload[] => uploads.filter((u) => asks(u, uploads));

/** A file that failed or was read with a warning, and that nothing newer answers. */
function asks(u: Upload, all: Upload[]): boolean {
  if (u.ai && !leftOut(u)) return u.ai.state === "to_check" || u.ai.state === "not_read" || u.ai.state === "not_asked"; // #957
  if (leftOut(u) || !(u.status === "rejected" || (u.warnings?.length ?? 0) > 0)) return false;
  // Each invoice PDF is its own invoice, so only the same name sent again answers it; a newer report of a marketplace does (#949).
  return !all.some((v) => v.section === u.section && v.created_at > u.created_at && !leftOut(v) && (u.section !== "own_invoices_pdf" || v.file_name === u.file_name));
}

/** Why a repeated file adds nothing, and which earlier file has it (#935, #949). */
export function repeatText(r: NonNullable<Upload["repeat_of"]>): string {
  const which = `${r.file_name}, added ${formatDateTimeIst(r.created_at)}${r.zip_name ? ` in ${r.zip_name}` : ""}`;
  return r.kind === "same_invoices" ? `Left out as a duplicate. Every invoice in it is already in ${which}. Nothing is counted twice.` : `Left out as a duplicate. It is the same file as ${which}. Nothing is counted twice.`;
}

/** What a seller reads for each state. A rejection shows the server's own words. */
export function statusText(u: Upload): string {
  if (u.repeat_of) return repeatText(u.repeat_of);
  if (u.ai) return u.ai.message; // #957: a scan or photo of your own invoice, in the server's words
  switch (u.status) {
    case "pending":
      return "Waiting for the file to arrive.";
    case "received":
    case "parsing":
      if (u.slow) return "This is taking longer than usual. Kartaa keeps trying on its own, and you can also try again now."; // #945
      return "Reading your file. You can leave this page; it keeps going.";
    case "parsed":
      // #903: Meesho's invoice list is read for its document numbers only, so it makes no run.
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
export const NOT_NEEDED = new Set(["gstr1_summary", "fee_report", "order_invoices_list", "invoice_pdfs_zip", "marketplace_order_invoice", "bill_to_you", "bill_marketplace_fee", "bill_by_seller", "non_gst_invoice", "non_gst_named", "non_gst_by_seller"]);
export const notNeeded = (u: Upload) => u.status === "rejected" && NOT_NEEDED.has(u.reject_reason ?? "");

/** Files kept in the list with a reason and never counted in a return (#949): duplicates, bills, non-GST invoices, side files. */
export const leftOut = (u: Upload) => notNeeded(u) || Boolean(u.repeat_of) || u.ai?.state === "set_aside" || u.ai?.state === "confirmed";

/** The four lists of a page: what waits for the seller, what is in the returns, what was left out; the rest is only under All. */
export type Group = "todo" | "returns" | "out" | "other";
export function groupOf(u: Upload, all: Upload[]): Group {
  if (leftOut(u)) return "out";
  if ((u.staged_run_ids?.length ?? 0) > 0 || asks(u, all)) return "todo";
  if (inReturns(u)) return "returns";
  return "other";
}

/** One file's chip in a page's list: where it stands with the returns, else its own state. */
export function fileChip(u: Upload): { label: string; tone: string } {
  if (leftOut(u) || u.ai) return statusChip(u);
  if (inReturns(u)) return { label: "In your returns", tone: "chip-ok" };
  if (u.status === "parsed" && (u.staged_run_ids?.length ?? 0) > 0) return { label: "Not in your returns yet", tone: "chip-warn" };
  return statusChip(u);
}

/** Where AI stands with a scan or photo (#957). `confirmed` is a second copy of a scan whose invoice is in the returns. */
const AI_CHIP: Record<NonNullable<Upload["ai"]>["state"], { label: string; tone: string }> = {
  not_asked: { label: "Waiting for you", tone: "chip-warn" },
  reading: { label: "AI is reading", tone: "chip-info" },
  to_check: { label: "Check it", tone: "chip-warn" },
  not_read: { label: "Not read", tone: "chip-bad" },
  confirmed: { label: "Duplicate", tone: "chip-info" },
  set_aside: { label: "Left out", tone: "chip-info" },
};

/** The short chip beside a section's name (mock v13): the state of its latest upload, in the server's own status. */
export function statusChip(u: Upload): { label: string; tone: string } {
  if (u.repeat_of) return { label: "Duplicate", tone: "chip-info" }; // #949
  if (u.ai) return AI_CHIP[u.ai.state]; // #957
  if (u.reject_reason?.startsWith("non_gst")) return { label: "Non-GST, not included", tone: "chip-info" };
  if (u.purchase?.state === "confirmed") return { label: "In Purchases", tone: "chip-ok" }; // #951
  if (notNeeded(u) && u.reject_reason?.startsWith("bill_")) return { label: "A purchase bill", tone: "chip-info" }; // #905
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
  const counted = uploads.filter((u) => !leftOut(u)); // a file that is not needed (#853) says nothing about the others
  if (counted.length === 0) return statusChip(uploads[0]);
  if (counted.some((u) => !settled(u))) return { label: "Reading", tone: "chip-info" };
  const waiting = counted.filter((u) => (u.staged_run_ids?.length ?? 0) > 0).length;
  if (waiting > 0) return { label: `${waiting} not in your returns yet`, tone: "chip-warn" };
  const toCheck = counted.filter((u) => u.ai?.state === "to_check").length;
  if (toCheck > 0) return { label: `${toCheck} to check`, tone: "chip-warn" }; // #957
  const refused = needsLook(counted).filter((u) => u.status === "rejected"); // several invoice PDFs can each need a look (#949)
  if (counted.some(inReturns) && refused.some((u) => u !== counted[0])) return { label: `${refused.length} not read`, tone: "chip-bad" };
  // Only the newest was refused: say so, not that nothing was read.
  if (counted[0].status === "rejected" && counted.some((u) => u.status === "parsed")) return { label: "Last file not read", tone: "chip-bad" };
  if (counted[0].status !== "parsed") return statusChip(counted[0]);
  return counted.some(inReturns) ? { label: "In your returns", tone: "chip-ok" } : statusChip(counted[0]);
}
