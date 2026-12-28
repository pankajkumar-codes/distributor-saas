import { describe, expect, it } from "vitest";

import { warningText } from "../../src/screens/onboarding/warnings";

// #899: rule 61A settles the filing-frequency points, so no warning sends the seller to a CA.
describe("onboarding warnings", () => {
  const codes = ["window_unknown", "outside_window", "last_return_unfiled", "aato_above_threshold"];

  it.each(codes)("%s names rule 61A and no CA", (code) => {
    const text = warningText(code);
    expect(text).toMatch(/rule 61A/i);
    expect(text).not.toMatch(/\bCA\b/);
  });

  it("an unknown code still gets a plain message", () => {
    expect(warningText("something_new")).toBe("Please check your business details.");
  });
});
