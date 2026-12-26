import { describe, expect, it } from "vitest";

import { cameFrom, keepCameFrom } from "../../src/auth/cameFrom";

describe("where a sign-up came from", () => {
  it("takes the campaign tags, the passed-on site and a known start from the query", () => {
    expect(cameFrom("?utm_source=Google&utm_medium=cpc&utm_campaign=x&ref=t.co&start=both", "", "www.kartaa.co.in")).toEqual({
      source: "Google", medium: "cpc", campaign: "x", referrer: "t.co", start: "both",
    });
  });

  it("uses the browser's referrer only when it is another site and no ref was passed on", () => {
    expect(cameFrom("", "https://www.google.com/", "www.kartaa.co.in")).toEqual({ referrer: "www.google.com" });
    expect(cameFrom("", "https://www.kartaa.co.in/", "www.kartaa.co.in")).toEqual({});
    expect(cameFrom("?ref=youtube.com", "https://www.google.com/", "www.kartaa.co.in")).toEqual({ referrer: "youtube.com" });
    expect(cameFrom("?start=elsewhere", "not a url", "www.kartaa.co.in")).toEqual({});
  });

  it("keeps only the known tags when moving between steps, beside the path's own query", () => {
    expect(keepCameFrom("/signup?start=gst", "?utm_source=g&email=a@b.c&ref=t.co")).toBe("/signup?start=gst&utm_source=g&ref=t.co");
    expect(keepCameFrom("/signup", "?other=1")).toBe("/signup");
  });

  it("cuts very long values", () => {
    expect(cameFrom(`?utm_source=${"a".repeat(500)}`, "", "h").source).toHaveLength(200);
  });
});
