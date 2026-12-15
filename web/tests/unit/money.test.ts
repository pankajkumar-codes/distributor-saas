import { describe, expect, it } from "vitest";

import { addAmounts, formatRupees } from "../../src/format/money";

describe("addAmounts (#737)", () => {
  it("adds decimal strings exactly, never through binary floating point", () => {
    expect(addAmounts(["0.1", "0.2"])).toBe("0.30");
    expect(addAmounts(["49950.10", "49950.10", "0", "0.10"])).toBe("99900.30");
    expect(addAmounts(["-5.25", "2"])).toBe("-3.25");
    expect(addAmounts(["1.125", "0.005"])).toBe("1.130");
    expect(addAmounts([])).toBe("0.00");
    expect(formatRupees(addAmounts(["99999999999999.99", "0.01"]))).toBe("₹10,00,00,00,00,00,000.00");
  });

  it("refuses something that isn't an amount", () => {
    expect(() => addAmounts(["12", "abc"])).toThrow();
  });
});
