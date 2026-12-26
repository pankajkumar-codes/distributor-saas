import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import { SUPPORT_SECTIONS, sectionNames } from "../../src/auth/supportSections";

// The server decides what each part holds (support_access.py, D-195); the names the owner ticks must be its names.
const server = readFileSync(join(__dirname, "../../../libs/platform_common/platform_common/support_access.py"), "utf8");

describe("the parts of a business an owner can share with support", () => {
  it("are the server's, in the server's order and words", () => {
    const block = /^SECTIONS[^=]*= \{([\s\S]*?)^\}/m.exec(server)![1];
    const theirs = [...block.matchAll(/"(\w+)": "([^"]+)"/g)].map(([, value, label]) => [value, label]);
    expect(SUPPORT_SECTIONS.map((s) => [s.value, s.label])).toEqual(theirs);
  });

  it("read as a sentence", () => {
    expect(sectionNames(["returns", "customers"])).toBe("Customers and GST filing");
    expect(sectionNames([])).toBe("");
  });
});
