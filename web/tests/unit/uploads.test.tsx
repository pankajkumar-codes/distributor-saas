import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { groupOf, sectionChip, statusChip } from "../../src/screens/uploads/sections";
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
function openWith(files: Record<string, unknown>[], page = "", times = 12, empty = 0) {
  resetSessionForTests();
  server = fakeApi();
  server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
  server.reply(ME, me("owner"));
  server.reply(CHANNELS, channels());
  server.reply(`GET ${BASE}`, ...Array.from({ length: times }, () => ({ status: 200, body: { uploads: files } })), ...Array.from({ length: empty }, () => ({ status: 200, body: { uploads: [] } })));
  window.history.replaceState(null, "", `/b/b-1/uploads${page}`);
  render(<App />);
}
afterEach(() => vi.unstubAllGlobals());
beforeEach(() => window.history.replaceState(null, "", "/"));

const sent = (path: string, method = "POST") => server.sent.filter((s) => s.path === path && s.method === method);
/** jsdom does not fire a <details> toggle in time for a test, so this opens it and says so. */
const openLine = (at: HTMLElement) => {
  const line = at.closest("details")!;
  line.open = true;
  fireEvent(line, new Event("toggle"));
};
const file = (name = "Your files") => screen.findByRole("region", { name });
const again = (...files: unknown[]) => server.reply(`GET ${BASE}`, ...Array.from({ length: 6 }, () => ({ status: 200, body: { uploads: files } })));
const card = async (name: string) => (await screen.findByRole("region", { name })) as HTMLElement;
const pick = (input: HTMLElement, name: string, body = "a,b\n1,2\n") => fireEvent.change(input, { target: { files: [new File([body], name)] } });

describe("upload page", () => {
  it("leads to a page for each place, each with one labelled upload (#949)", async () => {
    open();
    expect(await screen.findByRole("heading", { level: 1, name: "Upload your reports" })).toBeInTheDocument();
    for (const [name, path] of [["Amazon", "amazon"], ["Flipkart", "flipkart"], ["Meesho", "meesho"], ["Your own sales invoices", "own-invoices"]])
      expect(within(await card(name)).getByRole("link", { name: `Add files ${name}` })).toHaveAttribute("href", `/b/b-1/uploads/${path}`);
    expect(screen.queryByLabelText("Choose files")).toBeNull(); // a file is added on its own page
    fireEvent.click(within(await card("Meesho")).getByRole("link"));
    expect(await screen.findByRole("heading", { level: 1, name: "Meesho" })).toBeInTheDocument();
    expect(screen.getAllByLabelText("Choose files")).toHaveLength(1);
    expect(within(screen.getByRole("navigation", { name: "Upload pages" })).getByRole("link", { name: "Meesho" })).toHaveAttribute("aria-current", "page");
  });

  it("has no page for a platform the business doesn't sell on (#949)", async () => {
    open("owner", "/b/b-1/uploads/flipkart", { flipkart: false });
    expect(await screen.findByRole("heading", { name: /find/i })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Your files" })).toBeNull();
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
    open("owner", "/b/b-1/uploads/amazon");
    const amazon = await card("Add your Amazon files");
    await screen.findByText("No files yet. Add one above.");
    server.reply(`POST ${BASE}`, started);
    server.reply(STORE, { status: 204 });
    server.reply(`${BASE}/u-1/complete`, { status: 202, body: { job_id: "j-1" } });
    again(upload("parsed"));
    pick(amazon.querySelector("input")!, "amazon-oct.csv");
    fireEvent.click(amazon.querySelector("button")!);
    expect(await within(await file()).findByText("Read.")).toBeInTheDocument();
    expect(sent(BASE)[0].body).toEqual({ section: "amazon", file_name: "amazon-oct.csv", size_bytes: 8 });
    expect(sent(BASE)[0].headers.get("Idempotency-Key")).toBeTruthy();
    expect(sent(STORE)).toHaveLength(1);
    expect(sent(`${BASE}/u-1/complete`)).toHaveLength(1);
  });

  it("keeps the idempotency key when the server asked for a retry, and uses a new one after a failed send or a new file", async () => {
    open("owner", "/b/b-1/uploads/amazon");
    server.reply(`POST ${BASE}`, { status: 503 }, started, started);
    server.reply(STORE, { status: 403 });
    const amazon = await card("Add your Amazon files");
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
    openWith([upload("rejected", { reject_reason: "wrong_gstin", reject_message: "This file is for a different GSTIN." })], "/amazon");
    const row = (await within(await file()).findByText("amazon-oct.csv")).closest("li")!;
    expect(row).toHaveTextContent("This file is for a different GSTIN.");
    expect(within(row).getByText("Not read")).toBeInTheDocument();
  });

  it("polls a file that is still being read, and ends on the server's answer", async () => {
    openWith([upload("parsing")], "/amazon", 5);
    again(upload("parsed"));
    expect(await within(await file()).findByText(/Reading your file/)).toBeInTheDocument();
    expect(await within(await file()).findByText("Read.", {}, { timeout: 8000 })).toBeInTheDocument();
  }, 12000);

  it("lists your own invoice files, Excel and PDF, with the server's word on each", async () => {
    openWith([
      upload("stored", { id: "u-2", section: "own_invoices_excel", file_name: "sales.xlsx" }),
      upload("rejected", { id: "u-3", section: "own_invoices_pdf", file_name: "inv-1.pdf", reject_reason: "no_text_layer", reject_message: "This looks like a scan or a photo, so we can't read it. Type the rows or upload the Excel." }),
    ], "/own-invoices");
    const list = within(await file());
    expect(await list.findByText("Saved, not read yet.")).toBeInTheDocument(); // the reason is on the line itself
    expect(list.getByText("sales.xlsx")).toBeInTheDocument();
    expect(list.getByText("inv-1.pdf").closest("li")).toHaveTextContent("This looks like a scan or a photo");
    expect(within(await card("What to do next")).getAllByText("inv-1.pdf").length).toBeGreaterThan(0); // #937
  });

  it("refuses a wrong type or an empty file in the browser before sending anything", async () => {
    open("owner", "/b/b-1/uploads/amazon");
    const amazon = await card("Add your Amazon files");
    pick(amazon.querySelector("input")!, "notes.txt");
    expect(await screen.findByText("notes.txt: Choose a CSV, Excel, zip or PDF file.")).toBeInTheDocument();
    fireEvent.click(amazon.querySelector("button")!);
    pick(amazon.querySelector("input")!, "empty.csv", "");
    expect(await screen.findByText("empty.csv: That file is empty.")).toBeInTheDocument();
    expect(sent(BASE)).toHaveLength(0);
  });

  it("offers platforms CSV, Excel, zip and a PDF (a fee invoice, #905), and your own invoices Excel and PDF but no zip", async () => {
    open("owner", "/b/b-1/uploads/own-invoices");
    const own = await card("Add your invoices");
    expect(own.querySelector("input")!.getAttribute("accept")).toBe(".csv,.xlsx,.pdf");
    expect(own.querySelector("input")!.hasAttribute("multiple")).toBe(true);
    fireEvent.change(own.querySelector("input")!, { target: { files: [new File(["x"], "invoices.zip"), new File(["x"], "notes.txt")] } });
    expect(await screen.findByText("invoices.zip: Choose a CSV, Excel or PDF file.")).toBeInTheDocument();
    expect(screen.getByText("notes.txt: Choose a CSV, Excel or PDF file.")).toBeInTheDocument();
    fireEvent.click(own.querySelector("button")!);
    expect(sent(BASE)).toHaveLength(0);
    fireEvent.click(within(screen.getByRole("navigation", { name: "Upload pages" })).getByRole("link", { name: "Amazon" }));
    expect((await card("Add your Amazon files")).querySelector("input")!.getAttribute("accept")).toBe(".csv,.xlsx,.zip,.pdf");
  });

  it("sends each own-invoice file to the reader for its type, and retries only the one that failed", async () => {
    open("owner", "/b/b-1/uploads/own-invoices");
    const own = await card("Add your invoices");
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
    expect(screen.getByText(/Press Upload to send it again/)).toBeInTheDocument();
    const firstKey = sent(BASE)[1].headers.get("Idempotency-Key");
    fireEvent.click(own.querySelector("button")!);
    await vi.waitFor(() => expect(sent(BASE)).toHaveLength(3));
    expect(sent(BASE)[2].body).toMatchObject({ file_name: "inv-1.pdf", section: "own_invoices_pdf" }); // sales.xlsx is not sent again
    expect(sent(BASE)[2].headers.get("Idempotency-Key")).toBe(firstKey); // a 503 keeps the key
  });

  it("lets a CA look but not upload", async () => {
    open("ca", "/b/b-1/uploads/amazon");
    expect(await screen.findByRole("heading", { level: 1, name: "Amazon" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Choose files")).toBeNull();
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
    openWith([upload("rejected", { id: "u-9", section: "meesho", file_name: "fee.zip", inside: "fee_Nov.pdf", reject_reason: "bill_to_you", reject_message: "This is a bill made out to your business.", can_add_to_purchases: true })], "/meesho");
    server.reply("/api/v1/b/b-1/uploads/u-9/to-purchases", { status: 202, body: { file_id: "f-1", job_id: "j-1", purpose: "business_use" } });
    const meesho = within(await file());
    expect(await meesho.findByText("A purchase bill")).toBeInTheDocument();
    expect(meesho.getByText(/holds fee_Nov\.pdf/)).toBeInTheDocument(); // #956: the bill in the zip, and its own preview
    expect(meesho.getByRole("button", { name: "Preview invoice: fee_Nov.pdf" })).toBeInTheDocument();
    const section = meesho.getByLabelText("What fee.zip was bought for");
    expect(section).toHaveValue(""); // nothing is chosen for the seller
    fireEvent.click(meesho.getByRole("button", { name: "Add to Purchases" }));
    expect(meesho.getByRole("alert")).toHaveTextContent("Choose what it is for first.");
    expect(sent("/api/v1/b/b-1/uploads/u-9/to-purchases")).toHaveLength(0);
    fireEvent.change(section, { target: { value: "business_use" } });
    expect(meesho.queryByRole("alert")).toBeNull();
    fireEvent.click(meesho.getByRole("button", { name: "Add to Purchases" }));
    expect(await meesho.findByRole("link", { name: "Check it in Setup and business use" })).toHaveAttribute("href", "/b/b-1/purchases?section=business_use");
    expect(sent("/api/v1/b/b-1/uploads/u-9/to-purchases")).toHaveLength(1);
  });

  it("keeps every file left out in the list with its reason: duplicate, non-GST, purchase bill (#949)", async () => {
    const zip = { bundle_id: "bd-1", file_name: "november.zip" };
    const own = (id: string, name: string, status: string, over: Record<string, unknown> = {}) => upload(status, { id, section: "own_invoices_pdf", file_name: name, ...over });
    openWith([
      own("u-1", "INV-1.pdf", "parsed", { run_ids: ["r-1"], staged_run_ids: [] }),
      own("u-2", "INV-1-again.pdf", "parsed", { run_ids: ["r-2"], staged_run_ids: ["r-2"], from_zip: zip, repeat_of: { upload_id: "u-1", file_name: "INV-1.pdf", created_at: "2026-11-02T10:00:00Z", section: "own_invoices_pdf", zip_name: null, kind: "same_invoices" } }),
      own("u-3", "INV-2.pdf", "rejected", { reject_reason: "non_gst_invoice", reject_message: "Not included, because this is a non-GST invoice." }),
      own("u-4", "bill.pdf", "rejected", { reject_reason: "bill_to_you", reject_message: "This is a bill made out to your business.", can_add_to_purchases: true }),
    ], "/own-invoices");
    const files = within(await file());
    fireEvent.click(await files.findByRole("button", { name: "Left out 3" }));
    expect(window.location.search).toBe("?show=out");
    const list = within(files.getByRole("list", { name: "Files: Left out" }));
    expect(list.queryByText("INV-1.pdf")).toBeNull();
    for (const name of ["INV-1-again.pdf", "INV-2.pdf", "bill.pdf"]) openLine(await list.findByText(name));
    const again2 = list.getByText("INV-1-again.pdf").closest("li")!;
    await list.findByLabelText("What bill.pdf was bought for");
    expect(again2).toHaveTextContent("from november.zip");
    expect(again2).toHaveTextContent(/Every invoice in it is already in INV-1\.pdf, added .* Nothing is counted twice\./);
    expect(within(again2).queryByRole("button", { name: /Purchases|returns/ })).toBeNull();
    expect(list.getByText("INV-2.pdf").closest("li")).toHaveTextContent("Not included, because this is a non-GST invoice.");
    expect(list.getByText("Non-GST, not included")).toBeInTheDocument();
    expect(sent(`/api/v1/b/b-1/runs/r-2/confirm-check`, "GET")).toHaveLength(0);
    fireEvent.change(list.getByLabelText("What bill.pdf was bought for"), { target: { value: "resale" } });
    server.reply("/api/v1/b/b-1/uploads/u-4/to-purchases", { status: 202, body: { file_id: "f-1", job_id: "j-1", purpose: "resale" } });
    fireEvent.click(list.getByRole("button", { name: "Add to Purchases" }));
    expect(await list.findByRole("link", { name: "Check it in Goods to sell" })).toHaveAttribute("href", "/b/b-1/purchases");
    expect(sent("/api/v1/b/b-1/uploads/u-4/to-purchases")[0].body).toEqual({ purpose: "resale" });
  });

  it("adds the purchase bills found among the files together, and a photo only when it is ticked (#951)", async () => {
    const own = (id: string, name: string, reason: string, over: Record<string, unknown> = {}) => upload("rejected", { id, section: "own_invoices_pdf", file_name: name, reject_reason: reason, reject_message: "x", can_add_to_purchases: true, ...over });
    openWith([own("u-1", "fee.pdf", "bill_to_you"), own("u-2", "stock.pdf", "bill_to_you"), own("u-3", "photo.jpg", "photo"), own("u-4", "done.pdf", "bill_to_you", { can_add_to_purchases: false, purchase: { file_id: "f-9", purpose: "resale", state: "to_check" } })], "/own-invoices", 1, 20);
    const found = within(await screen.findByRole("list", { name: "Files to add" }));
    expect(found.getAllByRole("listitem")).toHaveLength(3);
    expect(found.getByLabelText("photo.jpg")).not.toBeChecked();
    openLine(screen.getByText("done.pdf"));
    expect(await screen.findByText(/It counts once you check and confirm it there/)).toBeInTheDocument();
    server.reply("/api/v1/b/b-1/uploads/u-1/to-purchases", { status: 202, body: { file_id: "f-1", job_id: "j-1", purpose: "resale" } });
    server.reply("/api/v1/b/b-1/uploads/u-2/to-purchases", { status: 409, body: { error: { code: "upload_not_a_bill", message: "Only a zip holding one bill can be added" } } });
    server.reply("/api/v1/b/b-1/uploads/u-3/to-purchases", { status: 202, body: { file_id: "f-3", job_id: "j-3", purpose: "resale" } });
    expect(screen.getByRole("button", { name: "Add 2 to Purchases" })).toBeInTheDocument();
    fireEvent.click(found.getByLabelText("photo.jpg"));
    fireEvent.click(screen.getByRole("button", { name: "Add 3 to Purchases" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Choose what it is for first.");
    expect(sent("/api/v1/b/b-1/uploads/u-1/to-purchases")).toHaveLength(0);
    fireEvent.change(screen.getByLabelText("What these bills were for"), { target: { value: "resale" } });
    fireEvent.click(screen.getByRole("button", { name: "Add 3 to Purchases" }));
    expect(await screen.findByText(/2 bills added to Purchase invoices/)).toBeInTheDocument();
    expect(screen.getByText("stock.pdf: Only a purchase bill can be added, and a zip only when it holds one bill.")).toBeInTheDocument();
    expect(sent("/api/v1/b/b-1/uploads/u-3/to-purchases")[0].body).toEqual({ purpose: "resale" });
  });

  it("adds a marketplace's fee bills with no section asked, and asks only for the other bills (#962)", async () => {
    const own = (id: string, name: string, reason: string) => upload("rejected", { id, section: "own_invoices_pdf", file_name: name, reject_reason: reason, reject_message: "x", can_add_to_purchases: true });
    openWith([own("u-1", "meesho.pdf", "bill_marketplace_fee"), own("u-2", "stock.pdf", "bill_to_you")], "/own-invoices", 1, 20);
    const found = within(await screen.findByRole("list", { name: "Files to add" }));
    server.reply("/api/v1/b/b-1/uploads/u-1/to-purchases", { status: 202, body: { file_id: "f-1", job_id: "j-1", purpose: "marketplace_fees" } });
    server.reply("/api/v1/b/b-1/uploads/u-2/to-purchases", { status: 202, body: { file_id: "f-2", job_id: "j-2", purpose: "resale" } });
    openLine(screen.getByText("meesho.pdf", { selector: "summary *" }));
    expect(await screen.findByRole("button", { name: "Add to Marketplace fees" })).toBeInTheDocument();
    expect(screen.queryByLabelText("What meesho.pdf was bought for")).not.toBeInTheDocument();
    fireEvent.click(found.getByLabelText("stock.pdf"));
    expect(screen.queryByLabelText("What the other bills were for")).not.toBeInTheDocument();
    fireEvent.click(found.getByLabelText("stock.pdf"));
    fireEvent.change(screen.getByLabelText("What the other bills were for"), { target: { value: "resale" } });
    fireEvent.click(screen.getByRole("button", { name: "Add 2 to Purchases" }));
    expect(await screen.findByRole("link", { name: "Check Marketplace fees" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Check Goods to sell" })).toBeInTheDocument();
    expect(sent("/api/v1/b/b-1/uploads/u-1/to-purchases")[0].body).toEqual({});
    expect(sent("/api/v1/b/b-1/uploads/u-2/to-purchases")[0].body).toEqual({ purpose: "resale" });
  });

  it("lists a month of 120 invoices a line each, a page at a time, and finds one by name (#949)", async () => {
    const many = Array.from({ length: 120 }, (_, i) => upload("parsed", { id: `u-${i}`, section: "own_invoices_pdf", file_name: `INV-${String(i + 1).padStart(4, "0")}.pdf`, run_ids: [`r-${i}`], staged_run_ids: i < 40 ? [`r-${i}`] : [] }));
    openWith(many, "/own-invoices");
    const files = within(await file());
    expect(await files.findByText("1–25 of 120 files")).toBeInTheDocument();
    expect(files.getAllByRole("listitem")).toHaveLength(25);
    fireEvent.change(files.getByLabelText("Search by file name"), { target: { value: "inv-0117" } });
    expect(await files.findByText("INV-0117.pdf")).toBeInTheDocument();
    await vi.waitFor(() => expect(files.getAllByRole("listitem")).toHaveLength(1));
  });

  it("lets the seller say an unreadable file is a non-GST invoice (#949)", async () => {
    const scan = upload("rejected", { id: "u-5", section: "own_invoices_pdf", file_name: "scan.pdf", reject_reason: "no_text_layer", reject_message: "A scan.", can_mark_non_gst: true });
    openWith([scan], "/own-invoices", 5);
    const said = { ...scan, reject_reason: "non_gst_by_seller", reject_message: "Not included, because you said this is a non-GST invoice.", can_mark_non_gst: false };
    server.reply(`${BASE}/u-5/non-gst`, { status: 200, body: said });
    again(said);
    const files = within(await file());
    openLine(await files.findByText("scan.pdf"));
    fireEvent.click(await files.findByRole("button", { name: "It's a non-GST invoice, leave it out" }));
    expect((await files.findAllByText("Not included, because you said this is a non-GST invoice."))[0]).toBeInTheDocument();
    expect(files.getByRole("button", { name: "Left out 1" })).toBeInTheDocument();
  });

  it("counts every unread invoice PDF as needing the seller, but an old marketplace report only until a newer one (#949)", () => {
    const f = (id: string, section: string, day: string, status = "rejected") => ({ ...base, id, section, file_name: `${id}.pdf`, status, created_at: `2026-11-${day}T10:00:00Z` }) as never;
    const pdfs = [f("1", "own_invoices_pdf", "01"), f("2", "own_invoices_pdf", "02", "parsed")];
    expect(groupOf(pdfs[0], pdfs)).toBe("todo");
    const reports = [f("1", "amazon", "01"), f("2", "amazon", "02", "parsed")];
    expect(groupOf(reports[0], reports)).toBe("other");
  });

  it("says a file is held up and sends it again (#945)", async () => {
    openWith([upload("received", { id: "u-8", slow: true })], "/amazon");
    server.reply("/api/v1/b/b-1/uploads/u-8/try-again", { status: 202, body: { job_id: "j-1" } });
    const amazon = await file();
    expect(await within(amazon).findByText(/taking longer than usual/)).toBeInTheDocument();
    fireEvent.click(within(amazon).getByRole("button", { name: "Try again" }));
    expect(await within(amazon).findByText("Sent again. Its answer shows here.")).toBeInTheDocument();
    expect(sent("/api/v1/b/b-1/uploads/u-8/try-again")).toHaveLength(1);
  });

  it("offers no Try again while a file is being read in the usual time (#945)", async () => {
    openWith([upload("received", { id: "u-8", slow: false })], "/amazon");
    const amazon = await file();
    expect(await within(amazon).findByText(/Reading your file/)).toBeInTheDocument();
    expect(within(amazon).queryByRole("button", { name: "Try again" })).toBeNull();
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

  it("shows a report that was read and a side file that isn't needed, each as what it is (#853)", async () => {
    openWith([upload("rejected", { id: "u-2", file_name: "summary.zip", reject_reason: "gstr1_summary", reject_message: "This is a GSTR-1 summary the marketplace made." }), upload("parsed", { id: "u-1", file_name: "mtr.zip" })], "/amazon");
    const files = within(await file());
    expect((await files.findByText("summary.zip")).closest("li")).toHaveTextContent("Not needed");
    expect(files.getByText("mtr.zip").closest("li")).toHaveTextContent("Read");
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
