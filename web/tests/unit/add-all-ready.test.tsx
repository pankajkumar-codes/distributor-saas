import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { AddAllReady } from "../../src/screens/uploads/AddAllReady";
import type { Upload } from "../../src/screens/uploads/sections";

const up = (id: string, staged: string[]): Upload =>
  ({ id, section: "own_invoices_pdf", file_name: `${id}.pdf`, size_bytes: 1, status: "parsed", reject_reason: null, reject_message: null, run_id: `r-${id}`, run_ids: [`r-${id}`], staged_run_ids: staged, created_at: "2026-11-02T10:00:00Z", raw_available: true }) as Upload;

function show(uploads: Upload[]) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <AddAllReady businessId="b-1" uploads={uploads} />
    </QueryClientProvider>,
  );
}

describe("Add every ready file (#853, #893)", () => {
  it("shows while two or more files still wait to be added", () => {
    show([up("a", ["r-a"]), up("b", ["r-b"]), up("c", [])]);
    expect(screen.getByRole("button", { name: "Add every ready file to my returns" })).toBeInTheDocument();
  });

  it("is gone once the files are already in the returns", () => {
    show([up("a", []), up("b", []), up("c", [])]);
    expect(screen.queryByRole("button", { name: "Add every ready file to my returns" })).toBeNull();
  });
});
