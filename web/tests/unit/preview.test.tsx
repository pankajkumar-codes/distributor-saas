import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PreviewButton } from "../../src/screens/preview/PreviewButton";
import { fakeApi } from "./fakeApi";

const pdf = vi.hoisted(() => ({ getDocument: vi.fn() }));
const support = vi.hoisted(() => ({ on: false }));
vi.mock("../../src/kit/SupportView", () => ({ useSupportView: () => (support.on ? { business_id: "b-1" } : undefined) }));
vi.mock("pdfjs-dist/legacy/build/pdf.mjs", () => ({ version: "9", GlobalWorkerOptions: {}, getDocument: pdf.getDocument }));

const AT = "/api/v1/b/b-1/uploads/u-1/preview";
let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  server = fakeApi();
  support.on = false;
  URL.createObjectURL = vi.fn(() => "blob:photo");
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => vi.unstubAllGlobals());

const show = (name: string, runIds?: string[]) => {
  const button = <PreviewButton businessId="b-1" source={{ of: "upload", id: "u-1" }} name={name} runIds={runIds} />;
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{button}</QueryClientProvider>);
  const at = screen.queryByRole("button", { name: /^Preview/ });
  if (at) fireEvent.click(at);
};
const answer = (kind: string, url: string | null = null) => server.reply(AT, { status: 200, body: { kind, file_name: "x", url } });

describe("Preview invoice (#950)", () => {
  it("draws a PDF without WebAssembly or forms, from this site's own files", async () => {
    answer("pdf", "https://store.test/file");
    server.reply("/file", { status: 200, body: {} });
    pdf.getDocument.mockReturnValue({ promise: Promise.resolve({ numPages: 7, getPage: () => new Promise(() => {}) }), destroy: vi.fn() });
    show("INV-1.pdf");
    expect(await screen.findByRole("img", { name: "Page 1 of 7" })).toBeInTheDocument();
    expect(pdf.getDocument).toHaveBeenCalledWith(expect.objectContaining({ useWasm: false, enableXfa: false, wasmUrl: "/pdf-9/" }));
    fireEvent.click(screen.getByRole("button", { name: "Show more pages (2 left)" }));
    expect(screen.getByRole("img", { name: "Page 7 of 7" })).toBeInTheDocument();
  });

  it("offers the download when a PDF can't be drawn", async () => {
    answer("pdf", "https://store.test/file");
    server.reply("/file", { status: 200, body: {} });
    pdf.getDocument.mockImplementation(() => ({ promise: Promise.reject(new Error("bad")), destroy: vi.fn() }));
    show("INV-1.pdf");
    expect(await screen.findByText(/can't be shown here/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download" })).toBeInTheDocument();
  });

  it("shows a photo as a picture of our own type", async () => {
    answer("image", "https://store.test/file");
    server.reply("/file", { status: 200, body: {} });
    show("bill.jpg");
    expect(await screen.findByRole("img", { name: "The file bill.jpg" })).toHaveAttribute("src", "blob:photo");
    expect((vi.mocked(URL.createObjectURL).mock.calls[0][0] as Blob).type).toBe("image/jpeg");
  });

  it("says when a file is no longer kept, and when it couldn't be opened", async () => {
    answer("gone");
    show("INV-1.pdf");
    expect(await screen.findByText(/no longer kept/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Download" })).toBeNull();
    fireEvent.click(screen.getAllByRole("button", { name: "Close" })[0]);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("lists the rows read from a sheet", async () => {
    answer("rows");
    server.reply("/api/v1/b/b-1/runs/r-1/rows", { status: 200, body: { rows: [{ row_id: "w-1", row_number: 2, file_name: "MTR.csv", status: "duplicate", shown: { invoice_number: "IN-1", taxable_value: "500.00" } }], has_more: false } });
    show("MTR.csv", ["r-1"]);
    expect(await screen.findByText("IN-1")).toBeInTheDocument();
    expect(screen.getByText("₹500.00")).toBeInTheDocument();
    expect(screen.getByText("Repeated in this file")).toBeInTheDocument();
  });

  it("is not offered in the support view", () => {
    support.on = true;
    show("INV-1.pdf");
    expect(screen.queryByRole("button")).toBeNull();
  });
});
