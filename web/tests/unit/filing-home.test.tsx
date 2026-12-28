import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { previousFy } from "../../src/format/dates";
import { fakeApi } from "./fakeApi";

const REFRESH = "/api/v1/auth/refresh";
const ME = "/api/v1/me/businesses";
const NOW = `/api/v1/b/b-1/returns`;
const me = (role = "owner") => ({
  status: 200,
  body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: "19ABCDE1234F1Z5", role, support_sections: ["returns"] }] },
});
const row = (over: Record<string, unknown>) => ({
  instance_id: crypto.randomUUID(),
  form: "GSTR1",
  period: "2026-Q3",
  period_label: "Oct–Dec 2026",
  period_start: "2026-10-01",
  period_end: "2026-12-31",
  due_date: "2027-01-13",
  due_date_confirmed: true,
  due_date_source_url: null,
  status: "open",
  ...over,
});
const ok = (returns: unknown[], filing_frequency = "quarterly") => ({ status: 200, body: { fy: "2026-27", filing_frequency, returns } });
const NOT_SET = { status: 200, body: { fy: "2026-27", filing_frequency: null, returns: [] } };

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
  server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
});
afterEach(() => vi.unstubAllGlobals());

function open(role = "owner") {
  server.reply(ME, me(role));
  window.history.replaceState(null, "", "/b/b-1/filing");
  render(<App />);
}

describe("Filing home", () => {
  it("opens the return the left menu asked for once the list is in (#863)", async () => {
    const g1 = row({ form: "GSTR1", instance_id: "g1-id" });
    const g3 = row({ form: "GSTR3B", instance_id: "g3-id", due_date: "2027-01-24" });
    server.reply(NOW, ok([g1, g3]), ok([]));
    server.reply(ME, me());
    window.history.replaceState(null, "", "/b/b-1/filing?open=w3b");
    render(<App />);
    await vi.waitFor(() => expect(window.location.pathname).toBe("/b/b-1/filing/g3-id/worksheet"));
  });

  it("shows the server's rows in order with its labels, only GSTR-1 and GSTR-3B", async () => {
    server.reply(
      NOW,
      ok([
        row({ form: "GSTR1", due_date: "2027-01-13" }),
        row({ form: "GSTR3B", due_date: "2027-01-24", period_label: "Oct–Dec 2026" }),
        row({ form: "IFF", period: "2026-10", period_label: "October 2026" }),
        row({ form: "PMT06", period: "2026-10", period_label: "October 2026" }),
      ]),
      ok([]),
    );
    open();
    const table = await screen.findByRole("table");
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("Oct–Dec 2026");
    expect(rows[0]).toHaveTextContent("01-Oct-2026 to 31-Dec-2026");
    expect(rows[0]).toHaveTextContent("GSTR-1");
    expect(rows[0]).toHaveTextContent("13-Jan-2027");
    expect(rows[1]).toHaveTextContent("GSTR-3B");
    expect(rows[1]).toHaveTextContent("24-Jan-2027");
    expect(screen.getByText("Quarterly (QRMP) filer.")).toBeInTheDocument();
    expect(within(table).queryByRole("button")).toBeNull(); // no filing action until the upload screens exist
    expect(within(table).getAllByText("Unless the government extends it")).toHaveLength(2);
  });

  it("offers the draft and the worksheet as row buttons, and a What you can add card with the sales channels", async () => {
    server.reply("/api/v1/b/b-1/channels", { status: 200, body: { amazon: true, flipkart: true, meesho: false, own_invoices: true, answered: true } });
    server.reply(NOW, ok([row({ form: "GSTR1" }), row({ form: "GSTR3B" })]), ok([]));
    open();
    await screen.findByRole("table");
    expect(screen.getByRole("link", { name: "Open GSTR-1 for Oct–Dec 2026" })).toHaveClass("btn");
    expect(screen.getByRole("link", { name: "Open the GSTR-3B worksheet for Oct–Dec 2026" })).toHaveClass("btn");
    const add = await screen.findByRole("region", { name: "What you can add" });
    expect(await within(add).findByText("Amazon, Flipkart")).toBeInTheDocument();
    expect(within(add).getByText("PDF and/or Excel")).toBeInTheDocument();
    expect(within(add).getByRole("link", { name: "Upload your reports" })).toHaveAttribute("href", "/b/b-1/uploads");
  });

  it("shows two periods a page, opening on the page with the return due now, and pages back to the earlier ones", async () => {
    const q = (n: number, start: string, end: string, status = "open") => [
      row({ form: "GSTR1", period: `2026-Q${n}`, period_label: `Q${n} 2026`, period_start: start, period_end: end, status }),
      row({ form: "GSTR3B", period: `2026-Q${n}`, period_label: `Q${n} 2026`, period_start: start, period_end: end, status }),
    ];
    const year = [...q(1, "2026-04-01", "2026-06-30", "filed_locked"), ...q(2, "2026-07-01", "2026-09-30", "filed_locked"), ...q(3, "2026-10-01", "2026-12-31"), ...q(4, "2027-01-01", "2027-03-31")];
    server.reply(NOW, ok(year), ok([]));
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-11-25T06:00:00Z"));
    onTestFinished(() => void vi.useRealTimers());
    open();
    const table = await screen.findByRole("table");
    expect(within(table).getAllByRole("row")).toHaveLength(5); // the header and four returns
    expect(within(table).getAllByText("Q3 2026")).toHaveLength(2); // today (25-Nov-2026) is in Q3
    expect(screen.getByText("3–4 of 4 periods")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Previous" }));
    expect(within(screen.getByRole("table")).getAllByText("Q1 2026")).toHaveLength(2);
    expect(screen.getAllByText("Marked as filed")).toHaveLength(4);
  });

  it("keeps each month's GSTR-1 and GSTR-3B on one page when last year has a lone open return (#410)", async () => {
    const next = (ym: string) => `2026-${String(Number(ym.slice(5)) + 1).padStart(2, "0")}`;
    const m = (ym: string, label: string, status = "open") => [
      row({ form: "GSTR1", period: ym, period_label: label, period_start: `${ym}-01`, period_end: `${ym}-28`, due_date: `${next(ym)}-11`, status }),
      row({ form: "GSTR3B", period: ym, period_label: label, period_start: `${ym}-01`, period_end: `${ym}-28`, due_date: `${next(ym)}-20`, status }),
    ];
    const lastYear = [row({ form: "GSTR3B", period: "2026-03", period_label: "March 2026", period_start: "2026-03-01", period_end: "2026-03-31", status: "open" })];
    const year = [...m("2026-04", "April 2026", "filed_locked"), ...m("2026-05", "May 2026", "filed_locked"), ...m("2026-06", "June 2026"), ...m("2026-07", "July 2026")];
    server.reply(NOW, ok(year, "monthly"), ok(lastYear, "monthly"));
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-07-10T06:00:00Z"));
    onTestFinished(() => void vi.useRealTimers());
    open();
    expect(await screen.findByText("3–4 of 5 periods")).toBeInTheDocument(); // opens on June, due 11 July, not July, still running (#674)
    fireEvent.click(screen.getByRole("button", { name: "Previous" }));
    expect(screen.getByText("1–2 of 5 periods")).toBeInTheDocument();
    for (let i = 0; i < 3; i++) {
      const table = screen.getByRole("table");
      for (const label of ["April 2026", "May 2026", "June 2026", "July 2026"]) {
        const n = within(table).queryAllByText(label).length;
        expect(n === 0 || n === 2).toBe(true); // a month shows with both its returns, or not at all
      }
      const next = screen.getByRole("button", { name: "Next" });
      if ((next as HTMLButtonElement).disabled) break;
      fireEvent.click(next);
    }
  });

  it("a monthly filer who joins on 9 December opens on November, the return due next, not December (#674)", async () => {
    const m = (ym: string, label: string, g1: string, g3: string) => [
      row({ form: "GSTR1", period: ym, period_label: label, period_start: `${ym}-01`, period_end: `${ym}-28`, due_date: g1, created_on: "2026-12-09" }),
      row({ form: "GSTR3B", period: ym, period_label: label, period_start: `${ym}-01`, period_end: `${ym}-28`, due_date: g3, created_on: "2026-12-09" }),
    ];
    const year = [...m("2026-10", "Oct 2026", "2026-11-11", "2026-11-20"), ...m("2026-11", "Nov 2026", "2026-12-11", "2026-12-20"), ...m("2026-12", "Dec 2026", "2027-01-11", "2027-01-20")];
    server.reply(NOW, ok(year, "monthly"));
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-09T06:00:00Z"));
    onTestFinished(() => void vi.useRealTimers());
    open();
    expect(await screen.findByText("1–2 of 3 periods")).toBeInTheDocument();
    expect(within(screen.getByRole("table")).getAllByText("Nov 2026")).toHaveLength(2);
  });

  it("after the 11th it opens on the last page, and Previous still reaches every earlier worksheet (#687)", async () => {
    const m = (ym: string, label: string, g1: string, g3: string) => [
      row({ form: "GSTR1", period: ym, period_label: label, period_start: `${ym}-01`, period_end: `${ym}-28`, due_date: g1, created_on: "2026-12-14" }),
      row({ form: "GSTR3B", period: ym, period_label: label, period_start: `${ym}-01`, period_end: `${ym}-28`, due_date: g3, created_on: "2026-12-14" }),
    ];
    const year = [...m("2026-10", "Oct 2026", "2026-11-11", "2026-11-20"), ...m("2026-11", "Nov 2026", "2026-12-11", "2026-12-20"), ...m("2026-12", "Dec 2026", "2027-01-11", "2027-01-20")];
    server.reply(NOW, ok(year, "monthly"));
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-14T00:41:00Z")); // 06:11 in India, when CI first failed
    onTestFinished(() => void vi.useRealTimers());
    open();
    expect(await screen.findByText("3–3 of 3 periods")).toBeInTheDocument(); // December's GSTR-1 is due next
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
    expect(screen.getByRole("link", { name: "Open the GSTR-3B worksheet for Dec 2026" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Previous" }));
    expect(screen.getByText("1–2 of 3 periods")).toBeInTheDocument();
    for (const label of ["Oct 2026", "Nov 2026"]) {
      expect(screen.getByRole("link", { name: `Open the GSTR-3B worksheet for ${label}` })).toHaveAttribute("href", expect.stringMatching(/\/worksheet$/));
    }
  });

  it("shows the date even when not confirmed yet, and for no date says to check the portal with an https source link only (D-106)", async () => {
    server.reply(
      NOW,
      ok([
        row({ due_date_confirmed: false, due_date_source_url: "https://example.gov/notice" }),
        row({ form: "GSTR3B", due_date_confirmed: false, due_date_source_url: "javascript:alert(1)" }),
        row({ form: "GSTR3B", period: "2026-Q2", period_label: "Jul–Sep 2026", due_date: null, due_date_confirmed: false, due_date_source_url: "https://example.gov/notice" }),
        row({ form: "GSTR3B", period: "2026-Q2", period_label: "Jul–Sep 2026", due_date: null, due_date_confirmed: false, due_date_source_url: "javascript:alert(1)" }),
      ]),
      ok([]),
    );
    open();
    await screen.findByRole("table");
    expect(screen.getAllByText("13-Jan-2027")).toHaveLength(2); // not confirmed yet, still shown
    expect(screen.getAllByText("No date available. Check on the GST portal.")).toHaveLength(2);
    const link = screen.getByRole("link", { name: "Where this date comes from" });
    expect(link).toHaveAttribute("href", "https://example.gov/notice");
    expect(screen.getAllByRole("link", { name: "Where this date comes from" })).toHaveLength(1);
  });

  it("shows each status in words, and monthly labels as sent", async () => {
    server.reply(
      NOW,
      ok(
        [
          row({ period: "2026-10", period_label: "October 2026", status: "filed_locked" }),
          row({ period: "2026-10", period_label: "October 2026", form: "GSTR3B", status: "unlocked" }),
          row({ period: "2026-09", period_label: "September 2026", status: "skipped" }),
        ],
        "monthly",
      ),
      ok([]),
    );
    open();
    await screen.findByRole("table");
    expect(screen.getByText("Marked as filed")).toBeInTheDocument();
    expect(screen.getByText("Reopened after filing")).toBeInTheDocument();
    expect(screen.getByText("Not required")).toBeInTheDocument();
    expect(screen.getByText("Monthly filer.")).toBeInTheDocument();
    expect(screen.getAllByText("October 2026")).toHaveLength(2);
  });

  it("adds last year's rows only while they are still open", async () => {
    server.reply(NOW, ok([row({ period_label: "Apr–Jun 2026", instance_id: "now" })]), ok([
      row({ period_label: "Jan–Mar 2026", instance_id: "a", status: "open" }),
      row({ period_label: "Oct–Dec 2025", instance_id: "b", status: "filed_locked" }),
    ]));
    open();
    expect(await screen.findByText("Jan–Mar 2026")).toBeInTheDocument();
    expect(screen.queryByText("Oct–Dec 2025")).toBeNull();
    const asked = server.sent.filter((s) => s.path === NOW).map((s) => new URL(s.url).searchParams.get("fy"));
    expect(asked).toEqual([null, previousFy("2026-27")]); // the server picks this year; last year is named from its answer
  });

  it("sends the user to Settings when no frequency is set, and doesn't ask for last year", async () => {
    server.reply(NOW, NOT_SET);
    open();
    const link = await screen.findByRole("link", { name: "Choose your filing frequency" });
    expect(link).toHaveAttribute("href", "/b/b-1/settings");
    expect(server.sent.filter((s) => s.path === NOW)).toHaveLength(1);
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("is NotFound for a business the user isn't in, without asking the server for it", async () => {
    server.reply(ME, me());
    window.history.replaceState(null, "", "/b/b-9/filing");
    render(<App />);
    expect(await screen.findByText(/couldn't find that page/i)).toBeInTheDocument();
    expect(server.paths()).not.toContain("/api/v1/b/b-9/returns");
  });

  it("lets a CA read it (the server decides, and the screen has no actions to hide)", async () => {
    server.reply(NOW, ok([row({})]), ok([]));
    open("ca");
    expect(await screen.findByRole("table")).toBeInTheDocument();
  });

  it("asks whether a past-due return was filed outside Kartaa, and marks it completed with the date and ARN (#424)", async () => {
    const r3b = row({ form: "GSTR3B", period: "2026-10", period_label: "October 2026", period_start: "2026-10-01", period_end: "2026-10-31", due_date: "2026-11-20" });
    const r1 = row({ form: "GSTR1", period: "2026-10", period_label: "October 2026", period_start: "2026-10-01", period_end: "2026-10-31", due_date: "2026-11-11", status: "filed_locked", arn: "AA19" });
    const later = row({ form: "GSTR1", period: "2026-11", period_label: "November 2026", period_start: "2026-11-01", period_end: "2026-11-30", due_date: "2026-12-11" });
    server.reply(NOW, ok([r1, r3b, later], "monthly"), ok([]), ok([r1, { ...r3b, status: "filed_locked", arn: "AB12" }, later], "monthly"));
    server.reply(`/api/v1/b/b-1/returns/${r3b.instance_id}/completed`, { status: 200, body: { status: "filed_locked", filed_on: "2026-11-21", arn: "AB12" } });
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-11-26T06:00:00Z"));
    onTestFinished(() => void vi.useRealTimers());
    open();
    await screen.findByRole("table");
    // Only the open return whose due date has passed asks; the filed one and the one not yet due do not.
    expect(screen.getAllByRole("button", { name: /outside Kartaa\? Mark as completed/ })).toHaveLength(1);
    expect(screen.getByText("Due date passed")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Filed outside Kartaa\? Mark as completed\s*\(GSTR-3B, October 2026\)$/ }));
    const form = screen.getByRole("form", { name: "Mark GSTR-3B for October 2026 as completed" });
    fireEvent.change(within(form).getByLabelText("Date you filed it"), { target: { value: "2026-11-21" } });
    fireEvent.change(within(form).getByLabelText("ARN"), { target: { value: " AB12 " } });
    fireEvent.click(within(form).getByRole("button", { name: "Mark as completed" }));
    expect(await screen.findByText("ARN AB12")).toBeInTheDocument();
    expect(server.sent.filter((x) => x.path === `/api/v1/b/b-1/returns/${r3b.instance_id}/completed`).map((x) => x.body)).toEqual([{ filed_on: "2026-11-21", arn: "AB12" }]);
    expect(screen.queryByRole("form")).toBeNull();
  });

  it("does not offer Mark as completed to a role that cannot mark returns filed", async () => {
    const r3b = row({ form: "GSTR3B", period: "2026-10", period_label: "October 2026", period_start: "2026-10-01", period_end: "2026-10-31", due_date: "2026-11-20" });
    server.reply(NOW, ok([r3b], "monthly"), ok([]));
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-11-26T06:00:00Z"));
    onTestFinished(() => void vi.useRealTimers());
    open("support");
    await screen.findByRole("table");
    expect(screen.getByText("Due date passed")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Mark as completed/ })).toBeNull();
  });
});
