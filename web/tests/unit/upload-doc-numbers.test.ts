import { describe, expect, it } from "vitest";

import { statusText, type Upload } from "../../src/screens/uploads/sections";

// #903: Meesho's invoice list is read for its document numbers only, so it makes no run and says what it was used for.
const up = (over: Partial<Upload>): Upload =>
  ({ id: "u", section: "meesho", file_name: "Tax_invoice_details.xlsx", size_bytes: 10, status: "parsed", reject_reason: null, reject_message: null, run_id: null, run_ids: [], staged_run_ids: [], created_at: "2026-11-30T00:00:00Z", raw_available: true, doc_numbers: 0, note: null, ...over }) as Upload;

describe("an upload of Meesho's invoice list", () => {
  it("says how many numbers it read and that the sales come from the sales report", () => {
    expect(statusText(up({ doc_numbers: 12 }))).toBe(
      "Read 12 invoice and credit-note numbers. They fill Documents issued (Table 13) in GSTR-1; the sales themselves come from the sales report, so nothing is counted twice.",
    );
  });

  it("a marketplace's own GSTR-1 summary says what it was used for, in the server's words (#910)", () => {
    const note = "Read Flipkart's own GSTR-1 summary for October 2026.";
    expect(statusText(up({ section: "flipkart", file_name: "GSTR.xlsx", note }))).toBe(note);
  });

  it("a sales report still just says Read.", () => {
    expect(statusText(up({ file_name: "tcs_sales.xlsx", run_id: "r", run_ids: ["r"] }))).toBe("Read.");
  });
});
