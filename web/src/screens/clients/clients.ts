import type { components } from "../../api/schema";

export type Client = components["schemas"]["ClientOut"];
export type ClientReturn = components["schemas"]["ClientReturnOut"];
export type ClientTab = "all" | "overdue" | "week" | "setup";

export const CLIENT_TABS: { value: ClientTab; label: string }[] = [
  { value: "all", label: "All" },
  { value: "overdue", label: "Overdue" },
  { value: "week", label: "Due this week" },
  { value: "setup", label: "Set up needed" },
];

/** Clients on one page: rows are two lines tall, so six (with the pager) fit one laptop screen at 1366x696 (rule UI-1). */
export const CLIENTS_PER_PAGE = 6;

/** Which tab a client counts under besides All. "Due this week" is the server's due_soon (due within 7 days). */
export function inTab(c: Client, tab: ClientTab): boolean {
  if (tab === "overdue") return c.status === "overdue";
  if (tab === "week") return c.days_to_next_due !== null && c.days_to_next_due !== undefined && c.days_to_next_due <= 7;
  if (tab === "setup") return c.status === "setup_needed";
  return true;
}

/** Name or GSTIN, ignoring case and spaces; an empty search matches everyone. */
export function matches(c: Client, q: string): boolean {
  const needle = q.replace(/\s+/g, "").toLowerCase();
  if (!needle) return true;
  return c.display_name.replace(/\s+/g, "").toLowerCase().includes(needle) || (c.gstin ?? "").toLowerCase().includes(needle);
}

export function statusChip(c: Client): { text: string; tone: "bad" | "warn" | "ok" | "" } {
  if (c.status === "overdue") return { text: "Overdue", tone: "bad" };
  if (c.status === "setup_needed") return { text: "Set up needed", tone: "" };
  if (c.status === "unavailable") return { text: "Couldn't load", tone: "warn" };
  if (c.status === "due_soon") {
    const d = c.days_to_next_due ?? 0;
    return { text: d === 0 ? "Due today" : d === 1 ? "Due tomorrow" : `Due in ${d} days`, tone: "warn" };
  }
  return { text: "On track", tone: "ok" };
}

export const ROLE_NAMES: Record<Client["role"], string> = { owner: "Owner", admin: "Admin", ca: "CA" };
export const FREQUENCY_NAMES = { monthly: "Monthly", quarterly: "Quarterly" } as const;

/** The page's name: "Clients" for someone who is a CA anywhere, otherwise "All businesses". */
export function pageTitle(roles: string[]): string {
  return roles.includes("ca") ? "Clients" : "All businesses";
}

/** The entry points show for a CA anywhere, or for someone who sees returns in two or more businesses. */
export function showClientView(roles: string[]): boolean {
  const withReturns = roles.filter((r) => r === "owner" || r === "admin" || r === "ca");
  return roles.includes("ca") || withReturns.length >= 2;
}
