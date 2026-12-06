import { formatDate } from "../../format/dates";
import { formatRupees } from "../../format/money";

/**
 * The WhatsApp reminder (#599 W-1 to W-3). Kartaa sends nothing: this builds the message and a wa.me link that opens
 * WhatsApp on the seller's own phone or computer with the text typed in. The number is optional and never stored.
 */
export type ReminderInvoice = { doc_number: string; doc_date: string; due_on: string; balance: string; overdue_days: number };

export function reminderText({ customer, business, invoices, owed, upiId }: {
  customer: string | null;
  business: string;
  invoices: ReminderInvoice[];
  owed: string;
  upiId?: string | null;
}): string {
  const n = invoices.length;
  const lines = invoices.map((i) => {
    const when = i.overdue_days > 0 ? `${i.overdue_days} day${i.overdue_days === 1 ? "" : "s"} overdue` : `due ${formatDate(i.due_on)}`;
    return `- ${i.doc_number} dated ${formatDate(i.doc_date)}: ${formatRupees(i.balance)} (${when})`;
  });
  return [
    `Namaste${customer ? ` ${customer}` : ""}, this is a friendly reminder from ${business}. ${n === 1 ? "1 invoice" : `${n} invoices`} for ${formatRupees(owed)} ${n === 1 ? "is" : "are"} due:`,
    ...lines,
    `${upiId ? `You can pay by UPI to ${upiId}. ` : ""}Thank you.`,
  ].join("\n");
}

/** A 10-digit Indian mobile number (optionally with +91, 91 or 0 in front and spaces or dashes) as 91XXXXXXXXXX. */
export function whatsappNumber(raw: string): string | null {
  const digits = raw.replace(/[\s\-()]/g, "").replace(/^\+/, "");
  const m = /^(?:91|0)?([6-9]\d{9})$/.exec(digits);
  return m ? `91${m[1]}` : null;
}

/** https://wa.me/<number>?text=..., or https://wa.me/?text=... to pick the contact in WhatsApp. */
export function whatsappLink(text: string, number: string | null): string {
  return `https://wa.me/${number ?? ""}?text=${encodeURIComponent(text)}`;
}
