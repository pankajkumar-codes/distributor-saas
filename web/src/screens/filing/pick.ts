// Which open return a screen leads with (#669, #672, #674), shared by Home, Your GST filing and the sidebar links.
// Only the server's due dates are read (D-106); nothing here works out a date.

type HomeRow = { form: string; status: string; due_date?: string | null; created_on?: string | null; has_work?: boolean };
const byDue = (a: HomeRow, b: HomeRow) => (a.due_date! < b.due_date! ? -1 : a.due_date! > b.due_date! ? 1 : 0);
const isOpen = (r: HomeRow, form: string) => r.form === form && (r.status === "open" || r.status === "unlocked");

/**
 * The open return of a form due next, from today on (#669). Someone who signs up on 9 December files November's
 * GSTR-1 (due 11 December), not October's, even though the quarter's earlier months exist as open returns too.
 */
export function nextDueReturn<T extends HomeRow>(rows: T[], form: string, today: string): T | undefined {
  return rows.filter((r) => isOpen(r, form) && r.due_date && r.due_date >= today).sort(byDue)[0];
}

/**
 * The oldest open return of a form that is overdue (#672): its server due date (D-106) is before today and on or
 * after the day Kartaa made the return, so it came due while the business used Kartaa. Months already past due
 * when the business joined (a December sign-up's October) are not counted; they stay on Your GST filing. Unless the
 * seller has put sales or entries into one (#859): a December sign-up who uploads November's reports works on November.
 */
export function overdueReturn<T extends HomeRow>(rows: T[], form: string, today: string): T | undefined {
  return rows
    .filter((r) => isOpen(r, form) && r.due_date && r.due_date < today && (r.has_work || (r.created_on && r.due_date >= r.created_on)))
    .sort(byDue)[0];
}

/** The return Home's next-step card works on: an overdue one first (#672), then the one due next (#669), then the earliest open one. */
export function currentReturn<T extends HomeRow>(rows: T[], form: string, today: string): T | undefined {
  return overdueReturn(rows, form, today) ?? nextDueReturn(rows, form, today) ?? rows.find((r) => isOpen(r, form));
}
