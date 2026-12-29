import { expect, it } from "vitest";

import { fewAtOnce } from "../../src/api/fewAtOnce";

it("never runs more than asked at once, runs every call, and a failure frees its place", async () => {
  const run = fewAtOnce(3);
  let now = 0;
  let most = 0;
  const work = (i: number) => async () => {
    most = Math.max(most, ++now);
    await new Promise((r) => setTimeout(r, 1));
    now--;
    if (i % 5 === 0) throw new Error("no");
    return i;
  };
  const out = await Promise.allSettled(Array.from({ length: 40 }, (_, i) => run(work(i))));
  expect(most).toBe(3);
  expect(out.filter((o) => o.status === "fulfilled")).toHaveLength(32);
});
