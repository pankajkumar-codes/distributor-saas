import type { SupportSection } from "../../auth/supportSections";
import type { Features } from "../../auth/useFeatures";
import { HELP_GROUPS, visibleGroups, type HelpAnswer } from "./helpContent";

/**
 * The problems a customer picks from before raising a support request (issue #812, docs/SUPPORT_REQUESTS.md).
 *
 * This is the one list to edit as we learn what customers ask about: add, rename, reorder or drop a category here and
 * ship the web app; the server needs no change. `code` is stored with each request so the team can count them, and
 * the server keeps the `label` the customer saw, so renaming a label never rewrites old requests. Keep a code once it
 * has been used (lowercase letters and _, 2-40 characters). `answers` are Help answer ids (helpContent.ts), shown
 * before the form so a known question is answered on the spot; an answer behind a switch that is off is left out. `section`
 * is the part of the business a problem is usually about, suggested when the owner gives support access from a request.
 */
export type SupportCategory = { code: string; label: string; hint: string; answers: string[]; section?: SupportSection };

export const SUPPORT_CATEGORIES: SupportCategory[] = [
  {
    code: "invoices",
    label: "Creating or sending an invoice",
    hint: "Making, changing, cancelling or sharing an invoice, credit note or debit note",
    answers: ["practice", "live-numbering", "change-invoice", "round-off", "send-invoice"],
    section: "invoices",
  },
  {
    code: "uploads",
    label: "Uploading a report or invoices",
    hint: "Marketplace reports, your own invoice sheets or PDFs, held rows",
    answers: ["which-reports", "other-platforms", "amazon", "held-rows", "who-uploads"],
    section: "uploads",
  },
  {
    code: "purchases",
    label: "Purchase bills or GSTR-2B",
    hint: "Adding a bill, reading a photo or PDF, matching with GSTR-2B",
    answers: ["bill-photo", "gstr2b", "rcm-unregistered"],
    section: "purchases",
  },
  {
    code: "returns",
    label: "My GST return or its file",
    hint: "Fixing the checks, due dates, making the file, GSTR-3B figures",
    answers: ["due-dates", "frequency", "ca-check", "after-filing"],
    section: "returns",
  },
  {
    code: "gst_portal",
    label: "Uploading the file on the GST portal",
    hint: "The portal refused the file, or its numbers differ from Kartaa's",
    answers: ["do-you-file", "portal-password"],
    section: "returns",
  },
  {
    code: "error",
    label: "Something failed or showed an error",
    hint: "A page did not load, a button gave an error, something looks wrong",
    answers: [],
  },
  {
    code: "sign_in",
    label: "Signing in or two-step codes",
    hint: "Codes not arriving, locked out, changing your email or password",
    answers: [],
  },
  {
    code: "account",
    label: "My account, team or data",
    hint: "Team members, support access, downloading or deleting your data, closing a business",
    answers: ["support-access", "data-location", "data-kept-how-long", "close-business", "accountant-clients"],
  },
  {
    code: "other",
    label: "Something else, or an idea",
    hint: "A question not listed here, or something you would like Kartaa to do",
    answers: [],
  },
];

/** The category with this code, if the list still has it. */
export function categoryFor(code: string | undefined): SupportCategory | undefined {
  return SUPPORT_CATEGORIES.find((c) => c.code === code);
}

/** The Help answers to show for a category, in the category's order, with these switches. */
export function answersFor(category: SupportCategory, features: Features): HelpAnswer[] {
  const shown = new Map(visibleGroups(features, HELP_GROUPS).flatMap((g) => g.answers.map((a) => [a.id, a] as const)));
  return category.answers.flatMap((id) => {
    const a = shown.get(id);
    return a ? [a] : [];
  });
}

/** What the customer sees for each status: who has the next move, in plain words. */
export const STATUS_LABEL: Record<"open" | "answered" | "closed", { text: string; chip: string }> = {
  open: { text: "Waiting for Kartaa support", chip: "chip chip-warn" },
  answered: { text: "Kartaa support replied", chip: "chip chip-info" },
  closed: { text: "Solved", chip: "chip chip-ok" },
};
