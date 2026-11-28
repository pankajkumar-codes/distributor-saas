// @vitest-environment node
// scripts/check-no-sourcemaps.mjs (#516): fails on source maps, and on anything that isn't a real build.
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, describe, expect, it } from "vitest";

const SCRIPT = join(__dirname, "..", "..", "scripts", "check-no-sourcemaps.mjs");
let dir = "";

function dist(files: Record<string, string>) {
  dir = mkdtempSync(join(tmpdir(), "dist-"));
  for (const [name, text] of Object.entries(files)) {
    mkdirSync(join(dir, name, ".."), { recursive: true });
    writeFileSync(join(dir, name), text);
  }
  return dir;
}
const check = (path: string) => spawnSync(process.execPath, [SCRIPT, path], { encoding: "utf8" });

afterEach(() => dir && rmSync(dir, { recursive: true, force: true }));

describe("check-no-sourcemaps", () => {
  it("passes a build with no source maps", () => {
    const r = check(dist({ "index.html": "<html></html>", "assets/index-a1.js": "console.log(1)", "assets/index-a1.css": "a{}" }));
    expect(r.status).toBe(0);
    expect(r.stdout).toContain("1 .js files checked");
  });

  it("fails on a .map file and on a sourceMappingURL comment", () => {
    const r = check(dist({ "index.html": "<html></html>", "assets/index-a1.js": "x\n//# sourceMappingURL=index-a1.js.map", "assets/index-a1.js.map": "{}" }));
    expect(r.status).toBe(1);
    expect(r.stderr).toContain("assets/index-a1.js.map: a source map file");
    expect(r.stderr).toContain("points at a source map");
  });

  it("fails on an empty dist, a dist with no index.html, and a dist with no script", () => {
    expect(check(dist({})).status).toBe(1);
    expect(check(dist({ "assets/index-a1.js": "1" })).status).toBe(1);
    const noScript = check(dist({ "index.html": "<html></html>" }));
    expect(noScript.status).toBe(1);
    expect(noScript.stderr).toContain("isn't a build");
  });

  it("fails when dist doesn't exist", () => {
    expect(check(join(tmpdir(), "no-such-dist-516")).status).toBe(1);
  });
});
