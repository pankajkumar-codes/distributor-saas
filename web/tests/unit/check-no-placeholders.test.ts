// @vitest-environment node
// scripts/check-no-placeholders.mjs (#658): placeholder text in a build that customers see fails the build.
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, describe, expect, it } from "vitest";

const SCRIPT = join(__dirname, "..", "..", "scripts", "check-no-placeholders.mjs");
const dirs: string[] = [];

function dist(files: Record<string, string>) {
  const dir = mkdtempSync(join(tmpdir(), "dist-"));
  dirs.push(dir);
  for (const [name, text] of Object.entries(files)) {
    mkdirSync(join(dir, name, ".."), { recursive: true });
    writeFileSync(join(dir, name), text);
  }
  return dir;
}
const check = (...paths: string[]) => spawnSync(process.execPath, [SCRIPT, ...paths], { encoding: "utf8" });

afterEach(() => dirs.splice(0).forEach((d) => rmSync(d, { recursive: true, force: true })));

describe("check-no-placeholders", () => {
  it("passes a clean build, including the normal word todo in code", () => {
    const r = check(dist({ "index.html": "<footer>© 2026 Kartaa</footer>", "assets/a.js": 'const s="todo";const g=/^TODO\\b/i;' }));
    expect(r.status).toBe(0);
  });

  it.each([
    ["TODO", '<span>Privacy policy <mark class="todo">TODO: link to the privacy policy</mark></span>'],
    ["TBD", "<p>Price TBD</p>"],
    ["FIXME", "<p>FIXME wording</p>"],
    ["lorem ipsum", "<p>Lorem ipsum dolor sit amet</p>"],
    ["example.invalid", '<a href="https://app.example.invalid">App</a>'],
  ])("fails on %s and names the file", (name, html) => {
    const r = check(dist({ "index.html": html }));
    expect(r.status).toBe(1);
    expect(r.stderr).toContain("index.html");
    expect(r.stderr).toContain(name);
  });

  it("checks every directory given (web app and landing page)", () => {
    const r = check(dist({ "index.html": "ok" }), dist({ "assets/x.js": 'x="TODO: later"' }));
    expect(r.status).toBe(1);
    expect(r.stderr).toContain("assets/x.js");
  });

  it("fails when the build is missing", () => {
    expect(check(join(tmpdir(), "no-such-dist-658")).status).toBe(1);
  });
});
