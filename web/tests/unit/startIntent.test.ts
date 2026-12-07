import { describe, expect, it } from "vitest";

import { startFrom, withStart } from "../../src/auth/startIntent";

describe("start intent (#624)", () => {
  it("reads only a start it knows", () => {
    expect(startFrom("?start=marketplace")).toBe("marketplace");
    expect(startFrom("?start=../../admin")).toBeNull();
    expect(startFrom("?next=/b/x")).toBeNull();
    expect(startFrom("")).toBeNull();
  });

  it("carries a known start to the next path and drops everything else", () => {
    expect(withStart("/onboarding/business", "?start=marketplace&x=1")).toBe("/onboarding/business?start=marketplace");
    expect(withStart("/onboarding/business", "?start=evil")).toBe("/onboarding/business");
    expect(withStart("/signup", "")).toBe("/signup");
  });
});
