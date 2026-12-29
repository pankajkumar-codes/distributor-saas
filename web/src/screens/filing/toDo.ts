// What is left to fix on a return, counted as things to do, not as invoice lines: one missing unit on 16 lines is one
// thing to fix (#933). Home's next-step card and the return page count the same way.

/** The check that asks for Documents issued (Table 13). It is a step of its own, so it is never one of the things to fix. */
export const TABLE13_CHECK = "C-08";

type Seen = { code: string; level: string; accepted?: boolean };

/** How many checks still need the person: one that blocks the file, or a warning not accepted yet. */
export function thingsToFix(findings: readonly Seen[], table13IsAStep = true): number {
  const open = findings.filter((f) => (f.level === "block" || (f.level === "warn" && !f.accepted)) && !(table13IsAStep && f.code === TABLE13_CHECK));
  return new Set(open.map((f) => `${f.code} ${f.level}`)).size;
}

export const things = (n: number) => (n === 1 ? "1 thing" : `${n} things`);
