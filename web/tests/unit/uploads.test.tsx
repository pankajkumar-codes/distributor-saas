import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { sectionChip, statusChip } from "../../src/screens/uploads/sections";
import { fakeApi } from "./fakeApi";

const REFRESH = "/api/v1/auth/refresh";
const ME = "/api/v1/me/businesses";
const BASE = "/api/v1/b/b-1/uploads";
const STORE = "/api/v1/dev/objects/upload";
const CHANNELS = "/api/v1/b/b-1/channels";
const channels = (over: Record<string, boolean> = {}) => ({ status: 200, body: { amazon: true, flipkart: true, meesho: true, own_invoices: true, answered: true, ...over } });
const me = (role: string) => ({ status: 200, body: { businesses: [{ business_id: "b-1", display_name: "Vaashi Essentials", gstin: null, role }] } });
const upload = (status: string, over: Record<string, unknown> = {}) => ({
  id: "u-1",
  section: "amazon",
  file_name: "amazon-oct.csv",
  size_bytes: 12,
  status,
  reject_reason: null,
  reject_message: null,
  run_id: null,
  raw_available: true,
  created_at: "2026-11-02T10:00:00Z",
  ...over,
});
const started = { status: 201, body: { upload_id: "u-1", upload: { url: `${window.location.origin}${STORE}`, fields: { key: "k", token: "t" }, expires_at: "2026-11-02T10:05:00Z" } } };

let server: ReturnType<typeof fakeApi>;
function open(role = "owner", path = "/b/b-1/uploads", chosen: Record<string, boolean> = {}) {
  resetSessionForTests();
  server = fakeApi();
  server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
  server.reply(ME, me(role));
  server.reply(CHANNELS, channels(chosen));
  server.reply(BASE, ...Array.from({ length: 5 }, () => ({ status: 200, body: { uploads: [] } })));
  window.history.replaceState(null, "", path);
  render(<App />);
}
afterEach(() => vi.unstubAllGlobals());
beforeEach(() => window.history.replaceState(null, "", "/"));

const sent = (path: string, method = "POST") => server.sent.filter((s) => s.path === path && s.method === method);
const card = async (name: string) => (await screen.findByRole("region", { name })) as HTMLElement;
const pick = (input: HTMLElement, name: string, body = "a,b\n1,2\n") => fireEvent.change(input, { target: { files: [new File([body], name)] } });

describe("upload page", () => {
  it("has one heading, a labelled card per section, and labelled file inputs", async () => {
    open();
    expect(await screen.findByRole("heading", { level: 1, name: "Upload your reports" })).toBeInTheDocument();
    for (const name of ["Amazon", "Flipkart", "Meesho", "Your own sales invoices"]) expect(await card(name)).toBeInTheDocument();
    expect(screen.getAllByLabelText("Choose a file")).toHaveLength(3);
    expect(screen.getAllByLabelText("Choose files")).toHaveLength(1); // your own invoices: several files
  });

  it("offers only the platforms chosen at setup", async () => {
    open("owner", "/b/b-1/uploads", { flipkart: false, meesho: false });
    expect(await card("Amazon")).toBeInTheDocument();
    expect(await card("Your own sales invoices")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Flipkart" })).toBeNull();
    expect(screen.queryByRole("region", { name: "Meesho" })).toBeNull();
  });

  it("offers no own-invoices card to a business that sells only on a platform", async () => {
    open("owner", "/b/b-1/uploads", { amazon: false, flipkart: true, meesho: false, own_invoices: false });
    expect(await card("Flipkart")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Your own sales invoices" })).toBeNull();
    expect(screen.getAllByRole("region").map((r) => r.getAttribute("aria-labelledby") && r.querySelector("h2")?.textContent)).toEqual(["Flipkart", "A zip of your reports"]); // the zip sits under the cards (mocks v16)
  });

  it("sends the person to Business details when nothing is chosen yet", async () => {
    open("owner", "/b/b-1/uploads", { amazon: false, flipkart: false, meesho: false, own_invoices: false, answered: false });
    expect(await screen.findByText(/You haven't said where you sell yet/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Choose it in Business details" })).toHaveAttribute("href", "/b/b-1/settings");
    expect(screen.queryAllByRole("region")).toHaveLength(0);
  });

  it("says when where-you-sell cannot be loaded, with Try again", async () => {
    resetSessionForTests();
    server = fakeApi();
    server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
    server.reply(ME, me("owner"));
    server.reply(CHANNELS, { status: 404 }, channels());
    server.reply(BASE, ...Array.from({ length: 5 }, () => ({ status: 200, body: { uploads: [] } })));
    window.history.replaceState(null, "", "/b/b-1/uploads");
    render(<App />);
    expect(await screen.findByText(/We couldn't load where you sell/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await card("Amazon")).toBeInTheDocument();
  });

  it("sends the file straight to storage, completes it, and shows the server's reading of it", async () => {
    open();
    server.reply(BASE, started);
    server.reply(STORE, { status: 204 });
    server.reply(`${BASE}/u-1/complete`, { status: 202, body: { job_id: "j-1" } });
    server.reply(`${BASE}/u-1`, { status: 200, body: upload("parsed") });
    const amazon = await card("Amazon");
    pick(amazon.querySelector("input")!, "amazon-oct.csv");
    fireEvent.click(amazon.querySelector("button")!);
    expect(await screen.findByText("Read.")).toBeInTheDocument();
    expect(sent(BASE)[0].body).toEqual({ section: "amazon", file_name: "amazon-oct.csv", size_bytes: 8 });
    expect(sent(BASE)[0].headers.get("Idempotency-Key")).toBeTruthy();
    expect(sent(STORE)).toHaveLength(1);
    expect(sent(`${BASE}/u-1/complete`)).toHaveLength(1);
    expect(window.location.search).toBe("?amazon=u-1"); // a reload resumes here
  });

  it("keeps the idempotency key when the server asked for a retry, and uses a new one after a failed send or a new file", async () => {
    open();
    server.reply(BASE, { status: 503 }, started, started);
    server.reply(STORE, { status: 403 });
    const amazon = await card("Amazon");
    const input = amazon.querySelector("input")!;
    const button = amazon.querySelector("button")!;
    pick(input, "a.csv");
    fireEvent.click(button);
    await screen.findByRole("alert"); // 503
    fireEvent.click(button);
    await vi.waitFor(() => expect(sent(STORE)).toHaveLength(1));
    await vi.waitFor(() => expect(sent(BASE)).toHaveLength(2));
    await screen.findByRole("alert"); // storage said 403
    const [first, second] = sent(BASE).map((s) => s.headers.get("Idempotency-Key"));
    expect(second).toBe(first); // same file, retry after a 503
    fireEvent.click(button);
    await vi.waitFor(() => expect(sent(BASE)).toHaveLength(3));
    expect(sent(BASE)[2].headers.get("Idempotency-Key")).not.toBe(second); // the failed send rotated it
  });

  it("shows the server's plain reason for a rejected file", async () => {
    open("owner", "/b/b-1/uploads?amazon=u-1");
    server.reply(`${BASE}/u-1`, { status: 200, body: upload("rejected", { reject_message: "This file is for a different GSTIN." }) });
    expect(await screen.findByText("This file is for a different GSTIN.")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("amazon-oct.csv");
  });

  it("polls a file that is still being read, and ends on the server's answer", async () => {
    open("owner", "/b/b-1/uploads?amazon=u-1");
    server.reply(`${BASE}/u-1`, { status: 200, body: upload("parsing") }, { status: 200, body: upload("parsed") });
    expect(await screen.findByText(/Reading your file/)).toBeInTheDocument();
    expect(await screen.findByText("Read.", {}, { timeout: 4000 })).toBeInTheDocument();
    expect(sent(`${BASE}/u-1`, "GET")).toHaveLength(2);
  });

  it("lists your own invoice files, Excel and PDF, with the server's word on each", async () => {
    resetSessionForTests();
    server = fakeApi();
    server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
    server.reply(ME, me("owner"));
    server.reply(CHANNELS, channels());
    const empty = { status: 200, body: { uploads: [] } };
    server.reply(BASE, empty, empty, empty, { status: 200, body: { uploads: [upload("stored", { id: "u-2", section: "own_invoices_excel", file_name: "sales.xlsx" })] } }, { status: 200, body: { uploads: [upload("rejected", { id: "u-3", section: "own_invoices_pdf", file_name: "inv-1.pdf", reject_message: "This looks like a scan or a photo, so we can't read it. Type the rows or upload the Excel." })] } });
    window.history.replaceState(null, "", "/b/b-1/uploads");
    render(<App />);
    expect(await screen.findByText("Saved, not read yet.")).toBeInTheDocument();
    expect(screen.getByText("sales.xlsx")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("This looks like a scan or a photo");
    expect(within(await card("Your own sales invoices")).getByText("inv-1.pdf")).toBeInTheDocument();
    expect(within(await card("What to do next")).getByText("inv-1.pdf")).toBeInTheDocument(); // the newest file was refused (#937)
  });

  it("refuses a wrong type or an empty file in the browser before sending anything", async () => {
    open();
    const amazon = await card("Amazon");
    pick(amazon.querySelector("input")!, "notes.txt");
    expect(await screen.findByText("Choose a CSV, Excel, zip or PDF file.")).toBeInTheDocument();
    fireEvent.click(amazon.querySelector("button")!);
    pick(amazon.querySelector("input")!, "empty.csv", "");
    expect(await screen.findByText("That file is empty.")).toBeInTheDocument();
    expect(sent(BASE)).toHaveLength(0);
  });

  it("offers platforms CSV, Excel, zip and a PDF (a fee invoice, #905), and your own invoices Excel and PDF but no zip", async () => {
    open();
    const own = await card("Your own sales invoices");
    expect(own.querySelector("input")!.getAttribute("accept")).toBe(".csv,.xlsx,.pdf");
    expect(own.querySelector("input")!.hasAttribute("multiple")).toBe(true);
    expect((await card("Amazon")).querySelector("input")!.getAttribute("accept")).toBe(".csv,.xlsx,.zip,.pdf");
    fireEvent.change(own.querySelector("input")!, { target: { files: [new File(["x"], "invoices.zip"), new File(["x"], "notes.txt")] } });
    expect(await screen.findByText("invoices.zip: Choose a CSV, Excel or PDF file.")).toBeInTheDocument();
    expect(screen.getByText("notes.txt: Choose a CSV, Excel or PDF file.")).toBeInTheDocument();
    fireEvent.click(own.querySelector("button")!);
    expect(sent(BASE)).toHaveLength(0);
  });

  it("sends each own-invoice file to the reader for its type, and retries only the one that failed", async () => {
    open();
    const own = await card("Your own sales invoices");
    server.reply(`POST ${BASE}`, started, { status: 503 }, { status: 503 }, started);
    server.reply(STORE, { status: 204 }, { status: 204 });
    server.reply(`${BASE}/u-1/complete`, { status: 202, body: { job_id: "j-1" } }, { status: 202, body: { job_id: "j-2" } });
    fireEvent.change(own.querySelector("input")!, {
      target: { files: [new File(["a,b\n1,2\n"], "sales.xlsx"), new File(["%PDF-1.4"], "inv-1.pdf")] },
    });
    fireEvent.click(own.querySelector("button")!);
    expect(await screen.findByText(/inv-1\.pdf: /)).toBeInTheDocument();
    expect(sent(BASE).map((s) => s.body)).toEqual([
      expect.objectContaining({ section: "own_invoices_excel", file_name: "sales.xlsx" }),
      expect.objectContaining({ section: "own_invoices_pdf", file_name: "inv-1.pdf" }),
    ]);
    expect(screen.getByText(/Press Upload to send these again/)).toBeInTheDocument();
    const firstKey = sent(BASE)[1].headers.get("Idempotency-Key");
    fireEvent.click(own.querySelector("button")!);
    await vi.waitFor(() => expect(sent(BASE)).toHaveLength(3));
    expect(sent(BASE)[2].body).toMatchObject({ file_name: "inv-1.pdf", section: "own_invoices_pdf" }); // sales.xlsx is not sent again
    expect(sent(BASE)[2].headers.get("Idempotency-Key")).toBe(firstKey); // a 503 keeps the key
  });

  it("lets a CA look but not upload", async () => {
    open("ca");
    expect(await screen.findByRole("heading", { level: 1, name: "Upload your reports" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Choose a file")).toBeNull();
    expect(screen.queryByRole("button", { name: "Upload" })).toBeNull();
    expect((await screen.findAllByText("Only an owner or admin can upload files.")).length).toBeGreaterThan(0);
  });

  it("shows the not-found page to billing, as the server does", async () => {
    open("billing");
    expect(await screen.findByRole("heading", { name: "You don't have access to this page" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Upload your reports" })).toBeNull();
    expect(sent(BASE, "GET")).toHaveLength(0);
  });
});

describe("upload card status chip", () => {
  const base = { id: "u-1", section: "amazon", file_name: "a.csv", size_bytes: 1, reject_reason: null, reject_message: null, run_id: null, raw_available: true, created_at: "2026-11-02T10:00:00Z" };
  const chipOf = (status: string) => statusChip({ ...base, status } as never);

  it("maps each server status to its own chip", () => {
    expect(chipOf("pending")).toEqual({ label: "Waiting", tone: "chip-info" });
    expect(chipOf("received")).toEqual({ label: "Reading", tone: "chip-info" });
    expect(chipOf("parsing")).toEqual({ label: "Reading", tone: "chip-info" });
    expect(chipOf("parsed")).toEqual({ label: "Read", tone: "chip-ok" });
    expect(chipOf("stored")).toEqual({ label: "Saved", tone: "chip-info" });
    expect(chipOf("rejected")).toEqual({ label: "Not read", tone: "chip-bad" });
    expect(chipOf("expired")).toEqual({ label: "Expired", tone: "chip-warn" });
  });

  it("says where the files of a card stand, not how many were read (#937)", () => {
    const f = (status: string, id: string, staged: string[] = []) => ({ ...base, id, status, run_ids: status === "parsed" ? [`r-${id}`] : [], staged_run_ids: staged }) as never;
    expect(sectionChip([])).toBeNull();
    expect(sectionChip([f("rejected", "1")])).toEqual({ label: "Not read", tone: "chip-bad" });
    // The newest failed but two earlier files were read: not "Not read".
    expect(sectionChip([f("rejected", "3"), f("parsed", "2"), f("parsed", "1")])).toEqual({ label: "Last file not read", tone: "chip-bad" });
    expect(sectionChip([f("rejected", "3"), f("parsed", "2", ["r-2"]), f("parsed", "1")])).toEqual({ label: "1 not in your returns yet", tone: "chip-warn" });
    expect(sectionChip([f("parsed", "2"), f("parsed", "1")])).toEqual({ label: "In your returns", tone: "chip-ok" });
    expect(sectionChip([f("parsing", "2"), f("parsed", "1")])).toEqual({ label: "Reading", tone: "chip-info" });
    expect(sectionChip([f("rejected", "2"), f("rejected", "1")])).toEqual({ label: "Not read", tone: "chip-bad" });
  });

  it("counts a side file the server says is not needed as neither read nor failed (#853)", () => {
    const f = (status: string, id: string, reject_reason: string | null = null) => ({ ...base, id, status, reject_reason }) as never;
    expect(statusChip(f("rejected", "1", "gstr1_summary"))).toEqual({ label: "Not needed", tone: "chip-info" });
    expect(sectionChip([f("rejected", "2", "fee_report"), f("parsed", "1")])).toEqual({ label: "Read", tone: "chip-ok" });
    expect(sectionChip([f("rejected", "3", "invoice_pdfs_zip"), f("rejected", "2", "unknown_layout"), f("parsed", "1")]))
      .toEqual({ label: "Last file not read", tone: "chip-bad" });
    expect(sectionChip([f("rejected", "1", "bill_to_you")])).toEqual({ label: "A purchase bill", tone: "chip-info" });
  });

  it("says nothing uploaded only once the list has loaded empty", async () => {
    open();
    const amazon = await card("Amazon");
    expect(await within(amazon).findByText("Nothing uploaded yet")).toBeInTheDocument();
  });

  it("shows the latest upload's state, not the empty claim, when there are uploads", async () => {
    resetSessionForTests();
    server = fakeApi();
    server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
    server.reply(ME, me("owner"));
    server.reply(CHANNELS, channels());
    server.reply(BASE, ...Array.from({ length: 8 }, () => ({ status: 200, body: { uploads: [upload("parsed")] } })));
    window.history.replaceState(null, "", "/b/b-1/uploads");
    render(<App />);
    const amazon = await card("Amazon");
    expect(await within(amazon).findByText("Read")).toBeInTheDocument();
    expect(within(amazon).queryByText("Nothing uploaded yet")).toBeNull();
  });

  it("offers a fee invoice uploaded with the sales reports to Purchases in one press (#905)", async () => {
    resetSessionForTests();
    server = fakeApi();
    server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
    server.reply(ME, me("owner"));
    server.reply(CHANNELS, channels());
    const bill = upload("rejected", { id: "u-9", section: "meesho", file_name: "fee.zip", reject_reason: "bill_to_you", reject_message: "This is a bill made out to your business." });
    server.reply(BASE, ...Array.from({ length: 8 }, () => ({ status: 200, body: { uploads: [bill] } })));
    server.reply("/api/v1/b/b-1/uploads/u-9/to-purchases", { status: 202, body: { file_id: "f-1", job_id: "j-1" } });
    window.history.replaceState(null, "", "/b/b-1/uploads");
    render(<App />);
    const meesho = await card("Meesho");
    expect(await within(meesho).findByText("A purchase bill")).toBeInTheDocument();
    fireEvent.click(within(meesho).getByRole("button", { name: "Add to Purchases" }));
    expect(await within(meesho).findByRole("link", { name: "Check it in Setup and business use" })).toHaveAttribute("href", "/b/b-1/purchases?section=business_use");
    expect(sent("/api/v1/b/b-1/uploads/u-9/to-purchases")).toHaveLength(1);
  });

  const openWith = (files: unknown[]) => {
    resetSessionForTests();
    server = fakeApi();
    server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
    server.reply(ME, me("owner"));
    server.reply(CHANNELS, channels());
    server.reply(BASE, ...Array.from({ length: 12 }, () => ({ status: 200, body: { uploads: files } })));
    window.history.replaceState(null, "", "/b/b-1/uploads");
    render(<App />);
  };

  it("says a file is held up and sends it again (#945)", async () => {
    openWith([upload("received", { id: "u-8", slow: true })]);
    server.reply("/api/v1/b/b-1/uploads/u-8/try-again", { status: 202, body: { job_id: "j-1" } });
    const amazon = await card("Amazon");
    expect(await within(amazon).findByText(/taking longer than usual/)).toBeInTheDocument();
    fireEvent.click(within(amazon).getByRole("button", { name: "Try again" }));
    expect(await within(amazon).findByText("Sent again. Its answer shows here.")).toBeInTheDocument();
    expect(sent("/api/v1/b/b-1/uploads/u-8/try-again")).toHaveLength(1);
  });

  it("offers no Try again while a file is being read in the usual time (#945)", async () => {
    openWith([upload("received", { id: "u-8", slow: false })]);
    const amazon = await card("Amazon");
    expect(await within(amazon).findByText(/Reading your file/)).toBeInTheDocument();
    expect(within(amazon).queryByRole("button", { name: "Try again" })).toBeNull();
  });

  it("folds files that are not sales away from your own invoices (#946)", async () => {
    const own = (id: string, name: string, status: string, over: Record<string, unknown> = {}) => upload(status, { id, section: "own_invoices_pdf", file_name: name, ...over });
    openWith([
      own("u-1", "INV-1.pdf", "parsed"),
      own("u-2", "fee.pdf", "rejected", { reject_reason: "bill_to_you", reject_message: "This is a bill made out to your business." }),
      own("u-3", "order.pdf", "rejected", { reject_reason: "marketplace_order_invoice", reject_message: "A marketplace order invoice." }),
    ]);
    const mine = await card("Your own sales invoices");
    const fold = (await within(mine).findAllByText(/Not counted as your sales/))[0].closest("details") as HTMLElement;
    expect(fold).not.toHaveAttribute("open");
    expect(within(fold).queryByText("INV-1.pdf")).toBeNull();
    fireEvent.change(within(fold).getAllByLabelText("What fee.pdf was bought for")[0], { target: { value: "resale" } });
    server.reply("/api/v1/b/b-1/uploads/u-2/to-purchases", { status: 202, body: { file_id: "f-1", job_id: "j-1" } });
    fireEvent.click(within(fold).getAllByRole("button", { name: "Add to Purchases" })[0]);
    expect((await within(fold).findAllByRole("link", { name: "Check it in Goods to sell" }))[0]).toHaveAttribute("href", "/b/b-1/purchases?section=resale");
    expect(sent("/api/v1/b/b-1/uploads/u-2/to-purchases")[0].body).toEqual({ purpose: "resale" });
  });

  it("says only the last Amazon file was not read when earlier ones were", async () => {
    resetSessionForTests();
    server = fakeApi();
    server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
    server.reply(ME, me("owner"));
    server.reply(CHANNELS, channels());
    const files = [upload("rejected", { id: "u-3" }), upload("parsed", { id: "u-2" }), upload("parsed", { id: "u-1" })];
    server.reply(BASE, ...Array.from({ length: 8 }, () => ({ status: 200, body: { uploads: files } })));
    window.history.replaceState(null, "", "/b/b-1/uploads");
    render(<App />);
    const amazon = await card("Amazon");
    expect(await within(amazon).findByText("Last file not read")).toBeInTheDocument();
    expect(within(amazon).queryByText("Not read")).toBeNull();
  });

  it("keeps the newest file that was read in view when a later one is a side file (#853)", async () => {
    resetSessionForTests();
    server = fakeApi();
    server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
    server.reply(ME, me("owner"));
    server.reply(CHANNELS, channels());
    const side = upload("rejected", { id: "u-2", file_name: "summary.zip", reject_reason: "gstr1_summary", reject_message: "This is a GSTR-1 summary the marketplace made." });
    const files = [side, upload("parsed", { id: "u-1", file_name: "mtr.zip" })];
    server.reply(BASE, ...Array.from({ length: 8 }, () => ({ status: 200, body: { uploads: files } })));
    window.history.replaceState(null, "", "/b/b-1/uploads");
    render(<App />);
    const amazon = await card("Amazon");
    expect(await within(amazon).findByText("This is a GSTR-1 summary the marketplace made.")).toBeInTheDocument();
    expect(within(amazon).getByText("mtr.zip")).toBeVisible(); // not folded under Earlier files
    expect(within(amazon).getByText("Read")).toBeInTheDocument();
  });

  it("makes no empty claim while the list is loading or after it failed", async () => {
    resetSessionForTests();
    server = fakeApi();
    server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
    server.reply(ME, me("owner"));
    server.reply(CHANNELS, channels());
    server.reply(BASE, ...Array.from({ length: 8 }, () => ({ status: 500, body: { error: { code: "internal", message: "" } } })));
    window.history.replaceState(null, "", "/b/b-1/uploads");
    render(<App />);
    const amazon = await card("Amazon");
    expect(within(amazon).queryByText("Nothing uploaded yet")).toBeNull(); // loading
    expect(await within(amazon).findByText("We couldn't load this", {}, { timeout: 8000 })).toBeInTheDocument(); // failed
    expect(within(amazon).queryByText("Nothing uploaded yet")).toBeNull();
  }, 12000);
});
