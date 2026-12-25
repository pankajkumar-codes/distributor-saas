import { describe, expect, it } from "vitest";

import {
  LOGO_SHAPE,
  MIN_SIGNATURE_BACKGROUND,
  SIGNATURE_SHAPE,
  backgroundOf,
  inkBox,
  looksLikePhoto,
  padToShape,
  shapeOk,
  withMargin,
  type Pixels,
} from "../../src/screens/settings/pictureShape";

/** A width x height picture of `bg`, with the cells for which `ink(x, y)` is true painted `fg`. */
function picture(width: number, height: number, ink: (x: number, y: number) => boolean,
  bg = [255, 255, 255, 255], fg = [20, 20, 20, 255]): Pixels {
  const data = new Uint8ClampedArray(width * height * 4);
  for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) data.set(ink(x, y) ? fg : bg, (y * width + x) * 4);
  return { width, height, data };
}

describe("signature and logo shapes (#760)", () => {
  it("finds the ink inside empty margins on white paper", () => {
    const p = picture(200, 100, (x, y) => x >= 50 && x < 150 && (y === 40 || y === 41));
    const { box, background } = inkBox(p);
    expect(box).toEqual({ x: 50, y: 40, width: 100, height: 2 });
    expect(background).toBe(0);
  });

  it("reads greyish paper from a phone photo as background", () => {
    const p = picture(120, 60, (x, y) => y === 30 && x > 10 && x < 110, [205, 200, 190, 255]);
    expect(backgroundOf(p)).toEqual([205, 200, 190, 255]);
    expect(inkBox(p).box).toEqual({ x: 11, y: 30, width: 99, height: 1 });
  });

  it("finds a drawn signature on a clear pad", () => {
    const p = picture(60, 20, (x, y) => (x + y) % 7 === 0 && x > 5 && x < 50, [0, 0, 0, 0], [17, 17, 17, 255]);
    const { box, background } = inkBox(p);
    expect(box?.x).toBe(6);
    expect(background).toBeGreaterThan(MIN_SIGNATURE_BACKGROUND);
  });

  it("says a photo is mostly not background", () => {
    // A poster: every cell a different colour from its neighbours, nothing like plain paper.
    const data = new Uint8ClampedArray(80 * 45 * 4);
    for (let i = 0; i < 80 * 45; i++) data.set([(i * 37) % 256, (i * 91) % 256, (i * 53) % 256, 255], i * 4);
    const { background } = inkBox({ width: 80, height: 45, data });
    expect(background).toBeLessThan(MIN_SIGNATURE_BACKGROUND);
  });

  it("refuses a dark poster even when its border colour fills most of it, and takes ink on paper", () => {
    const strokes = (x: number, y: number) => y === 20 && x > 10 && x < 70;
    expect(looksLikePhoto(picture(80, 45, strokes, [30, 60, 70, 255], [240, 200, 60, 255]))).toBe(true);
    // Paper with a stroke that rises across it: mostly paper.
    expect(looksLikePhoto(picture(80, 45, (x, y) => y === 5 + Math.floor(x / 3), [210, 205, 195, 255]))).toBe(false);
    // The pad's clear background is not dark.
    expect(looksLikePhoto(picture(80, 45, (x, y) => y === 5 + Math.floor(x / 3), [0, 0, 0, 0]))).toBe(false);
  });

  it("has no box for a blank picture", () => {
    expect(inkBox(picture(30, 10, () => false))).toEqual({ box: null, background: 1 });
  });

  it("takes a signature 2 to 8 times as wide as tall and a logo from square to 4 times as wide", () => {
    expect(shapeOk(200, 100, SIGNATURE_SHAPE)).toBe(true);
    expect(shapeOk(800, 100, SIGNATURE_SHAPE)).toBe(true);
    expect(shapeOk(355, 200, SIGNATURE_SHAPE)).toBe(false);
    expect(shapeOk(400, 400, LOGO_SHAPE)).toBe(true);
    expect(shapeOk(90, 100, LOGO_SHAPE)).toBe(true);
    expect(shapeOk(203, 360, LOGO_SHAPE)).toBe(false); // a portrait photo
    expect(shapeOk(401, 100, LOGO_SHAPE)).toBe(false);
  });

  it("widens short initials and heightens a long line to the signature shape", () => {
    expect(padToShape(100, 100, SIGNATURE_SHAPE)).toEqual({ width: 200, height: 100 });
    expect(padToShape(900, 100, SIGNATURE_SHAPE)).toEqual({ width: 900, height: 113 });
    expect(padToShape(300, 100, SIGNATURE_SHAPE)).toEqual({ width: 300, height: 100 });
  });

  it("keeps a margin inside the picture", () => {
    expect(withMargin({ x: 2, y: 50, width: 100, height: 10 }, 120, 100)).toEqual({ x: 0, y: 46, width: 106, height: 18 });
  });
});
