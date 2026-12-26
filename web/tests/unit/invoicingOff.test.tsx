import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { fakeApi } from "./fakeApi";

// A business that has turned its own invoicing off (#814): the buttons stay, greyed out, and say how to turn it on.
const B = "/api/v1/b/b-1";
const ok = (body: unknown) => ({ status: 200, body });
const DOC = { id: "d-1", doc_number: "INV/26-12/000001", kind: "invoice", doc_date: "2026-12-05", counterparty_name: "Asha Stores", doc_total: "118.00", is_practice: false, cancel_reason: null };

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
  server.reply("/api/v1/auth/refresh", ok({ access_token: "t", expires_in: 3600 }));
});
afterEach(() => vi.unstubAllGlobals());

function open(path: string, { role = "owner", invoicing = false, documents = [DOC] as object[], products = [] as object[] } = {}) {
  server.reply("/api/v1/me/businesses", ok({ businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: "19ABCDE1234F1Z5", role }] }));
  const n = ok({ live: true, live_available: true, invoicing, scope: "gstin_kind_month", max_length: 16, max_prefix_length: 3, series: [] });
  server.reply(`GET ${B}/numbering`, n, n, n);
  const list = ok({ documents, limit: 25, offset: 0, has_more: false });
  server.reply(`GET ${B}/documents`, list, list, list);
  server.reply(`GET ${B}/drafts`, ok({ items: [], has_more: false, next_cursor: null }));
  server.reply(`GET ${B}/customers`, ok({ items: [], has_more: false }));
  server.reply(`GET ${B}/products`, ok({ items: products, has_more: false }));
  window.history.replaceState(null, "", `/b/b-1/${path}`);
  render(<App />);
}
const inMain = () => within(screen.getByRole("main"));
const menu = () => within(screen.getByRole("navigation", { name: "Main" }));

describe("while invoicing is off", () => {
  it("keeps New invoice on the screen but only says how to turn invoicing on", async () => {
    open("documents");
    const top = await waitFor(() => inMain().getByRole("button", { name: "New invoice" }));
    expect(top).toHaveAttribute("aria-disabled", "true");
    expect(screen.queryByRole("link", { name: "New invoice" })).toBeNull(); // none of the menu, top bar or page still links there
    expect(screen.getByText(/Invoicing is off\./)).toBeInTheDocument();
    fireEvent.click(top);
    const box = screen.getByRole("dialog", { name: "Invoicing is off" });
    expect(within(box).getByText("Turn it on in Settings to create invoices.")).toBeInTheDocument();
    expect(within(box).getByRole("link", { name: "Turn it on" })).toHaveAttribute("href", "/b/b-1/settings/invoicing");
    fireEvent.click(within(box).getByRole("button", { name: "Go back" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(await screen.findByRole("link", { name: "INV/26-12/000001" })).toBeInTheDocument(); // what was issued still opens
  });

  it("tells someone who can't change settings whom to ask", async () => {
    open("documents", { role: "billing" });
    fireEvent.click(await waitFor(() => inMain().getByRole("button", { name: "New invoice" })));
    const box = screen.getByRole("dialog");
    expect(within(box).getByText("Ask an owner or admin of this business to turn it on.")).toBeInTheDocument();
    expect(within(box).queryByRole("link", { name: "Turn it on" })).toBeNull();
  });

  it.each(["invoices/new", "documents/d-1/adjust"])("%s opened by its address shows the message, not the form", async (path) => {
    open(path);
    await waitFor(() => expect(inMain().getByText(/Invoicing is off\./)).toBeInTheDocument());
    expect(screen.getByRole("link", { name: "Turn it on in Settings" })).toHaveAttribute("href", "/b/b-1/settings/invoicing");
    expect(within(screen.getByRole("main")).queryByRole("textbox")).toBeNull();
  });

  it("leaves out of the menu the invoice lists that are empty, and keeps the others", async () => {
    open("documents", { documents: [], products: [{ id: "p-1" }] });
    for (const name of ["Issued invoices", "Draft invoices", "Customers", "File from own invoices"]) {
      await waitFor(() => expect(menu().queryByRole("link", { name })).toBeNull());
    }
    expect(menu().getByRole("link", { name: "Products" })).toBeInTheDocument();
    expect(menu().getByRole("link", { name: "Purchase invoices" })).toBeInTheDocument();
    expect(menu().getByRole("button", { name: "New invoice" })).toHaveAttribute("aria-disabled", "true");
    expect(menu().getByRole("link", { name: "GSTR-1" })).toBeInTheDocument();
  });

  it("changes nothing for a business that invoices", async () => {
    open("documents", { invoicing: true, documents: [] });
    expect((await screen.findAllByRole("link", { name: "New invoice" })).length).toBeGreaterThan(1);
    expect(menu().getByRole("link", { name: "Issued invoices" })).toBeInTheDocument();
    expect(screen.queryByText(/Invoicing is off/)).toBeNull();
  });
});
