// Amounts arrive as decimal strings and are shown from the string alone: never through
// Number, so nothing is rounded by binary floating point (CLAUDE.md rule 7).

/** "123456.5" as "₹1,23,456.50" (Indian grouping, two decimals). A malformed value is shown as is. */
export function formatRupees(amount: string): string {
  const m = /^\s*(-?)(\d+)(?:\.(\d+))?\s*$/.exec(amount);
  if (!m) return amount;
  const [, sign, whole, fraction = ""] = m;
  if (fraction.length > 2 && /[1-9]/.test(fraction.slice(2))) return amount; // not ours to round
  const digits = whole.replace(/^0+(?=\d)/, "");
  const zero = /^0+$/.test(digits) && !/[1-9]/.test(fraction);
  const last3 = digits.slice(-3);
  const rest = digits.slice(0, -3).replace(/\B(?=(\d{2})+$)/g, ",");
  return `${zero ? "" : sign}₹${rest ? `${rest},` : ""}${last3}.${fraction.slice(0, 2).padEnd(2, "0")}`;
}

/** An amount added to or taken from a total, with its sign: "+₹0.50", "-₹0.49" (#782, the Round off line). */
export function formatSigned(amount: string): string {
  const shown = formatRupees(amount);
  return shown.startsWith("₹") && /[1-9]/.test(amount) ? `+${shown}` : shown;
}

/** A GST rate string such as "18" or "0.25" as "18%". */
export function formatRate(rate: string): string {
  return /^\d+(\.\d+)?$/.test(rate.trim()) ? `${rate.trim()}%` : rate;
}

/** The sum of decimal strings such as "120.50" and "9.5", as a decimal string, added as whole numbers (never through Number). */
export function addAmounts(amounts: string[]): string {
  const parts = amounts.map((a) => /^\s*(-?)(\d+)(?:\.(\d+))?\s*$/.exec(a));
  if (parts.some((p) => !p)) throw new Error("not an amount");
  const scale = Math.max(2, ...parts.map((p) => (p![3] ?? "").length));
  const total = parts.reduce((sum, p) => {
    const [, sign, whole, fraction = ""] = p!;
    const n = BigInt(whole + fraction.padEnd(scale, "0"));
    return sum + (sign ? -n : n);
  }, 0n);
  const negative = total < 0n;
  const digits = (negative ? -total : total).toString().padStart(scale + 1, "0");
  return `${negative ? "-" : ""}${digits.slice(0, -scale)}.${digits.slice(-scale)}`;
}
