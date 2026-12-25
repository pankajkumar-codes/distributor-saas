/**
 * The shape checks for a signature or logo picture (#760), as plain functions over pixels so they can be tested
 * without a canvas. The server checks the same shapes again from the file's header (business/picture.py) and its
 * answer wins; the words here are the server's.
 *
 * - Signature: prints in a 60 x 12 mm space, so it must be 2 to 8 times as wide as tall. The browser trims the empty
 *   margins around it, then widens a short one (initials) with background to 2:1. A picture that isn't on light paper,
 *   or is mostly not paper, such as a photo or a poster, is refused. Only the browser can tell: the server never
 *   decodes pixels.
 * - Logo: prints beside the business's name, at most 50 mm wide and 18 mm tall, so it must be square (0.9 allowed for
 *   a square cropped a little short) or wider, up to 4 times as wide as tall. Empty margins are trimmed first.
 */

export type Shape = { min: number; max: number };
export const SIGNATURE_SHAPE: Shape = { min: 2, max: 8 };
export const LOGO_SHAPE: Shape = { min: 0.9, max: 4 };

export const LOGO_SHAPE_PROBLEM =
  "The logo must be square or wider than it is tall, up to 4 times as wide. Use your business logo, not a photo.";
export const SIGNATURE_PHOTO_PROBLEM =
  "That picture looks like a photo, not a signature. Sign on plain white paper and crop the photo close around the signature.";
export const SIGNATURE_BUSY_PROBLEM =
  "We couldn't tell your signature from the background. Sign on plain white paper and take the photo so that only the paper shows around it.";
export const SIGNATURE_EMPTY_PROBLEM = "We couldn't find a signature in that picture. Sign in dark ink on plain white paper.";

/** RGBA pixels, as a canvas's ImageData has them. */
export type Pixels = { width: number; height: number; data: ArrayLike<number> };
export type Box = { x: number; y: number; width: number; height: number };

/** A pixel this far (summed over R, G and B) from the background colour is ink, not background. */
const INK_DISTANCE = 120;
/** A signature's trimmed box must be at least this share background; less is a photo. */
export const MIN_SIGNATURE_BACKGROUND = 0.6;
/** Paper is light: an opaque background darker than this (the mean of R, G and B) is a photo or a poster. */
const MIN_PAPER = 130;

function median(values: number[]): number {
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.floor(sorted.length / 2)] ?? 0;
}

/** The background colour: the median of the border pixels, channel by channel. */
export function backgroundOf(p: Pixels): [number, number, number, number] {
  const r: number[] = [], g: number[] = [], b: number[] = [], a: number[] = [];
  const take = (x: number, y: number) => {
    const i = (y * p.width + x) * 4;
    r.push(p.data[i]); g.push(p.data[i + 1]); b.push(p.data[i + 2]); a.push(p.data[i + 3]);
  };
  for (let x = 0; x < p.width; x++) {
    take(x, 0);
    take(x, p.height - 1);
  }
  for (let y = 1; y < p.height - 1; y++) {
    take(0, y);
    take(p.width - 1, y);
  }
  return [median(r), median(g), median(b), median(a)];
}

/**
 * The box around everything that is not background, and the share of that box that is background (1 when the picture
 * is all background and the box is null).
 */
export function inkBox(p: Pixels): { box: Box | null; background: number } {
  const [br, bg, bb, ba] = backgroundOf(p);
  const clearBackground = ba < 32;
  const isInk = (i: number) => {
    const a = p.data[i + 3];
    if (clearBackground) return a >= 32;
    if (a < 32) return false;
    return Math.abs(p.data[i] - br) + Math.abs(p.data[i + 1] - bg) + Math.abs(p.data[i + 2] - bb) > INK_DISTANCE;
  };
  let left = p.width, top = p.height, right = -1, bottom = -1;
  for (let y = 0; y < p.height; y++) {
    for (let x = 0; x < p.width; x++) {
      if (!isInk((y * p.width + x) * 4)) continue;
      if (x < left) left = x;
      if (x > right) right = x;
      if (y < top) top = y;
      if (y > bottom) bottom = y;
    }
  }
  if (right < 0) return { box: null, background: 1 };
  const box = { x: left, y: top, width: right - left + 1, height: bottom - top + 1 };
  let ink = 0;
  for (let y = box.y; y < box.y + box.height; y++) {
    for (let x = box.x; x < box.x + box.width; x++) if (isInk((y * p.width + x) * 4)) ink++;
  }
  return { box, background: 1 - ink / (box.width * box.height) };
}

/** Whether the background is clear, or light enough to be paper. */
export function onPaper(p: Pixels): boolean {
  const [r, g, b, a] = backgroundOf(p);
  return a < 32 || (r + g + b) / 3 >= MIN_PAPER;
}

/** Whether an uploaded signature looks like a photo: not on light paper (or a clear background), or mostly not paper. */
export function looksLikePhoto(p: Pixels): boolean {
  return !onPaper(p) || inkBox(p).background < MIN_SIGNATURE_BACKGROUND;
}

/** Whether a width x height picture is within the shape. */
export function shapeOk(width: number, height: number, shape: Shape): boolean {
  const ratio = width / height;
  return ratio >= shape.min - 1e-9 && ratio <= shape.max + 1e-9;
}

/** The size of a canvas that holds a width x height picture, widened or heightened with background to fit the shape. */
export function padToShape(width: number, height: number, shape: Shape): { width: number; height: number } {
  const ratio = width / height;
  if (ratio < shape.min) return { width: Math.ceil(height * shape.min), height };
  if (ratio > shape.max) return { width, height: Math.ceil(width / shape.max) };
  return { width, height };
}

/** A box grown by `margin` of its larger side on every side, kept inside a width x height picture. */
export function withMargin(box: Box, width: number, height: number, margin = 0.04): Box {
  const m = Math.round(Math.max(box.width, box.height) * margin);
  const x = Math.max(0, box.x - m), y = Math.max(0, box.y - m);
  return { x, y, width: Math.min(width, box.x + box.width + m) - x, height: Math.min(height, box.y + box.height + m) - y };
}
