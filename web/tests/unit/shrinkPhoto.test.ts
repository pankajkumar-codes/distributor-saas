import { describe, expect, it } from "vitest";

import { shrinkPhoto } from "../../src/screens/purchases/shrinkPhoto";

describe("shrinkPhoto (#595)", () => {
  it("leaves a small photo, a PDF and a HEIC unchanged", async () => {
    const small = new File([new Uint8Array(10)], "bill.jpg", { type: "image/jpeg" });
    const pdf = new File([new Uint8Array(4_000_000)], "bill.pdf", { type: "application/pdf" });
    const heic = new File([new Uint8Array(4_000_000)], "bill.heic", { type: "image/heic" });
    for (const f of [small, pdf, heic]) expect(await shrinkPhoto(f)).toBe(f);
  });

  it("sends a big photo unchanged when the browser can't redraw it", async () => {
    const big = new File([new Uint8Array(4_000_000)], "bill.jpg", { type: "image/jpeg" });
    expect(await shrinkPhoto(big)).toBe(big); // jsdom has no createImageBitmap: the server checks the file anyway
  });
});
