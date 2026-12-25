import { describe, expect, it } from "vitest";

import { cleanLogo, cleanSignature, type Clean } from "../../src/screens/settings/cleanPicture";
import type { Pixels } from "../../src/screens/settings/pictureShape";

type RGB = [number, number, number];
/** A width x height opaque picture with `at(x, y)` as its colours. */
function picture(width: number, height: number, at: (x: number, y: number) => RGB): Pixels {
  const data = new Uint8ClampedArray(width * height * 4);
  for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) data.set([...at(x, y), 255], (y * width + x) * 4);
  return { width, height, data };
}
const pixel = (c: Clean, x: number, y: number) => [...c.data.slice((y * c.width + x) * 4, (y * c.width + x) * 4 + 4)];
const alpha = (c: Clean, x: number, y: number) => pixel(c, x, y)[3];
/** Paper with grain, and a shadow that takes 45% of the light at the left edge and none from x = 200 on. */
const shadowed = (x: number, y: number): RGB => {
  const light = Math.min(1, 0.55 + (x / 200) * 0.45) + (((x * 7 + y * 13) % 5) - 2) * 0.006;
  return [205 * light, 203 * light, 198 * light];
};
/** A wavy stroke 6 pixels thick from x = 60 to 340. */
const stroke = (x: number, y: number) => x >= 60 && x < 340 && Math.abs(y - 80 - 25 * Math.sin(x / 25)) < 4;

function signature(ink: RGB, paper = shadowed) {
  const c = cleanSignature(picture(400, 160, (x, y) => (stroke(x, y) ? ink : paper(x, y))));
  if (!c || c === "busy") throw new Error(`not cleaned: ${c}`);
  return c;
}

describe("removing the background of a signature (D-173)", () => {
  it("leaves only the ink, with no paper or shadow, in the ink's own colour", () => {
    const c = signature([50, 40, 110]);
    for (let y = 0; y < 160; y += 3) {
      for (let x = 0; x < 400; x += 3) {
        const away = Math.min(...[-6, 0, 6].flatMap((dx) => [-6, 0, 6].map((dy) => (stroke(x + dx, y + dy) ? 0 : 1))));
        if (away) expect(alpha(c, x, y)).toBe(0);
      }
    }
    const [r, g, b, a] = pixel(c, 200, Math.round(80 + 25 * Math.sin(8)));
    expect(a).toBe(255);
    expect(Math.abs(r - 50) + Math.abs(g - 40) + Math.abs(b - 110)).toBeLessThan(12);
    expect(c.box.x).toBeGreaterThan(55);
    expect(c.box.x + c.box.width).toBeLessThan(345);
  });

  it.each([["black", [25, 25, 25]], ["blue", [40, 60, 170]], ["red", [190, 40, 45]], ["green", [30, 120, 60]]] as [string, RGB][])(
    "keeps a %s pen", (_, ink) => {
      const c = signature(ink);
      for (let x = 70; x < 330; x += 10) expect(alpha(c, x, Math.round(80 + 25 * Math.sin(x / 25)))).toBeGreaterThan(200);
    });

  it("drops specks on the paper", () => {
    const c = signature([30, 30, 60], (x, y) => ((x === 30 && y === 20) || (x === 370 && y === 140) ? [90, 90, 90] : shadowed(x, y)));
    expect(alpha(c, 30, 20)).toBe(0);
    expect(alpha(c, 370, 140)).toBe(0);
  });

  it("finds nothing on blank paper, shadow or not", () => {
    expect(cleanSignature(picture(400, 160, shadowed))).toBeNull();
  });

  it("says a patterned background is busy", () => {
    const cloth = (x: number, y: number): RGB => ((x >> 3) + (y >> 3)) % 2 ? [60, 90, 120] : [215, 205, 190];
    expect(cleanSignature(picture(400, 160, (x, y) => (stroke(x, y) ? [20, 20, 20] : cloth(x, y))))).toBe("busy");
  });
});

describe("removing the background of a logo (D-173)", () => {
  // A dark ring with a green dot in it: the hole between them is background too.
  const ring = (back: RGB, art: RGB = [10, 20, 25]) => (x: number, y: number): RGB => {
    const d = Math.hypot(x - 60, y - 60);
    return d < 10 ? [20, 120, 40] : d > 25 && d < 45 ? art : back;
  };

  it("takes white away around and inside the artwork and keeps its colours", () => {
    const c = cleanLogo(picture(120, 120, ring([254, 254, 254])))!;
    expect(alpha(c, 2, 2)).toBe(0);
    expect(alpha(c, 60, 78)).toBe(0); // inside the ring
    expect(pixel(c, 60, 95)).toEqual([10, 20, 25, 255]);
    expect(pixel(c, 60, 60)).toEqual([20, 120, 40, 255]);
  });

  it("looks the same as before when put back on its background, pale colours too", () => {
    const back: RGB = [255, 255, 255];
    const p = picture(120, 120, ring(back, [250, 215, 120]));
    const c = cleanLogo(p)!;
    for (let i = 0; i < 120 * 120; i += 7) {
      const a = c.data[i * 4 + 3] / 255;
      for (let k = 0; k < 3; k++) expect(Math.abs(c.data[i * 4 + k] * a + 255 * (1 - a) - p.data[i * 4 + k])).toBeLessThan(3);
    }
  });

  it("leaves a logo on a dark, patterned or already clear background alone", () => {
    expect(cleanLogo(picture(120, 120, ring([20, 40, 90], [255, 255, 255])))).toBeNull();
    expect(cleanLogo(picture(120, 120, (x, y) => [(x * 37) % 256, (y * 91) % 256, 230]))).toBeNull();
    const clear = picture(120, 120, ring([255, 255, 255]));
    const data = Uint8ClampedArray.from(clear.data, (v, i) => (i % 4 === 3 && clear.data[i - 1] === 255 ? 0 : v));
    expect(cleanLogo({ ...clear, data })).toBeNull();
  });
});
