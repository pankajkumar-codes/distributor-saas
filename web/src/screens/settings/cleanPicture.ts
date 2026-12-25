/**
 * Removes the background of an uploaded signature or logo (D-173), as plain functions over pixels so they run in the
 * browser and can be tested without a canvas. Nothing is sent anywhere: the picture is cleaned on the person's device.
 *
 * - Signature: ink on paper. The paper's colour is estimated around every stroke, so a shadow or uneven light counts as
 *   paper. What is darker than the paper around it is ink; specks are dropped and the grain inside strokes evened out.
 * - Logo: artwork on one plain light colour. That colour goes everywhere, inside letters too. The colours left, put
 *   back on white paper, look as they did. A logo on a dark or patterned background is left alone (null): a white
 *   logo cut from a dark square would vanish on white paper.
 */
import { backgroundOf, type Box, type Pixels } from "./pictureShape";

export type Clean = { width: number; height: number; data: Uint8ClampedArray<ArrayBuffer>; box: Box };

const clamp01 = (v: number) => (v < 0 ? 0 : v > 1 ? 1 : v);

/** A box blur of `src` with the given radius, run three times, which is close to a Gaussian. Edges repeat. */
function blur(src: Float32Array, w: number, h: number, radius: number): Float32Array {
  const r = Math.max(1, Math.round(radius));
  let from = Float32Array.from(src), to = new Float32Array(src.length);
  const pass = (lines: number, length: number, line: number, step: number) => {
    for (let l = 0; l < lines; l++) {
      const at = (i: number) => l * line + Math.min(length - 1, Math.max(0, i)) * step;
      let sum = 0;
      for (let i = -r; i <= r; i++) sum += from[at(i)];
      for (let i = 0; i < length; i++) {
        to[at(i)] = sum / (2 * r + 1);
        sum += from[at(i + r + 1)] - from[at(i - r)];
      }
    }
    [from, to] = [to, from];
  };
  for (let n = 0; n < 3; n++) {
    pass(h, w, w, 1);
    pass(w, h, 1, w);
  }
  return from;
}

/** The largest (or smallest) value within `r` pixels each way: a square dilation (or erosion). */
function spread(src: Float32Array, w: number, h: number, r: number, pick: (a: number, b: number) => number): Float32Array {
  const across = new Float32Array(src.length), out = new Float32Array(src.length);
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      let v = src[y * w + x];
      for (let i = Math.max(0, x - r); i <= Math.min(w - 1, x + r); i++) v = pick(v, src[y * w + i]);
      across[y * w + x] = v;
    }
  }
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      let v = across[y * w + x];
      for (let i = Math.max(0, y - r); i <= Math.min(h - 1, y + r); i++) v = pick(v, across[i * w + x]);
      out[y * w + x] = v;
    }
  }
  return out;
}

/** The connected areas of `weak` pixels that hold at least `least` `strong` ones, so faint specks go. */
function solidAreas(weak: Uint8Array, strong: Uint8Array, w: number, h: number, least: number): Uint8Array {
  const kept = new Uint8Array(weak.length), seen = new Uint8Array(weak.length), queue = new Int32Array(weak.length);
  for (let start = 0; start < weak.length; start++) {
    if (!weak[start] || seen[start]) continue;
    let head = 0, tail = 0, count = 0;
    queue[tail++] = start;
    seen[start] = 1;
    while (head < tail) {
      const i = queue[head++];
      count += strong[i];
      const x = i % w, y = (i - x) / w;
      for (let ny = Math.max(0, y - 1); ny <= Math.min(h - 1, y + 1); ny++) {
        for (let nx = Math.max(0, x - 1); nx <= Math.min(w - 1, x + 1); nx++) {
          const j = ny * w + nx;
          if (weak[j] && !seen[j]) {
            seen[j] = 1;
            queue[tail++] = j;
          }
        }
      }
    }
    if (count >= least) for (let k = 0; k < tail; k++) kept[queue[k]] = 1;
  }
  return kept;
}

/** The box around what is left, or null when nothing is. */
function boxOf(data: Uint8ClampedArray, w: number, h: number): Box | null {
  let left = w, top = h, right = -1, bottom = -1;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      if (data[(y * w + x) * 4 + 3] < 24) continue;
      if (x < left) left = x;
      if (x > right) right = x;
      if (y < top) top = y;
      if (y > bottom) bottom = y;
    }
  }
  return right < 0 ? null : { x: left, y: top, width: right - left + 1, height: bottom - top + 1 };
}

/** The paper's colour at every pixel, as three planes, estimated on a quarter-size copy from the paper around the ink. */
function paperOf(p: Pixels): Float32Array[] {
  const w = Math.ceil(p.width / 4), h = Math.ceil(p.height / 4);
  const small = [0, 1, 2].map(() => new Float32Array(w * h));
  const count = new Float32Array(w * h);
  for (let y = 0; y < p.height; y++) {
    for (let x = 0; x < p.width; x++) {
      const s = (y >> 2) * w + (x >> 2), i = (y * p.width + x) * 4;
      count[s]++;
      for (let c = 0; c < 3; c++) small[c][s] += p.data[i + c];
    }
  }
  for (const plane of small) for (let i = 0; i < plane.length; i++) plane[i] /= count[i];
  // Closing (largest, then smallest) fills strokes narrower than the window with the paper beside them. Ink is where
  // any channel is clearly below its own closing, so red and blue pens show as well as black.
  const reach = Math.max(3, Math.round(Math.max(w, h) * 0.035));
  const ink = new Float32Array(w * h);
  for (const plane of small) {
    const closed = spread(spread(plane, w, h, reach, Math.max), w, h, reach, Math.min);
    for (let i = 0; i < ink.length; i++) if (closed[i] - plane[i] > closed[i] * 0.08) ink[i] = 1;
  }
  const nearInk = spread(ink, w, h, 2, Math.max);
  const paper = nearInk.map((v) => 1 - v);
  const near = Math.max(2, Math.round(Math.max(w, h) * 0.008)), far = near * 6;
  const nearWeight = blur(paper, w, h, near), farWeight = blur(paper, w, h, far);
  return small.map((plane) => {
    const known = plane.map((v, i) => v * paper[i]);
    const a = blur(known, w, h, near), b = blur(known, w, h, far);
    const est = a.map((v, i) => {
      const weight = nearWeight[i] + 1e-3 * farWeight[i];
      return weight > 1e-6 ? (v + 1e-3 * b[i]) / weight : 255;
    });
    // Back to full size, blending between the small pixels.
    const full = new Float32Array(p.width * p.height);
    for (let y = 0; y < p.height; y++) {
      const fy = Math.min(h - 1, Math.max(0, (y + 0.5) / 4 - 0.5)), y0 = Math.floor(fy), y1 = Math.min(h - 1, y0 + 1), ty = fy - y0;
      for (let x = 0; x < p.width; x++) {
        const fx = Math.min(w - 1, Math.max(0, (x + 0.5) / 4 - 0.5)), x0 = Math.floor(fx), x1 = Math.min(w - 1, x0 + 1), tx = fx - x0;
        full[y * p.width + x] = (est[y0 * w + x0] * (1 - tx) + est[y0 * w + x1] * tx) * (1 - ty)
          + (est[y1 * w + x0] * (1 - tx) + est[y1 * w + x1] * tx) * ty;
      }
    }
    return full;
  });
}

/** Less darkening than this against the paper is grain; from FIRM on it surely is ink. */
const GRAIN = 0.12, FIRM = 0.28;
/** Ink on more of the picture's edge than this is a table, a finger or a pattern, not a signature on paper. */
const MAX_EDGE_INK = 0.1;
/** A signature's strokes cover at most this much of the box around them. */
const MAX_INK = 0.4;

/** Only the ink of a signature on paper; "busy" when the paper can't be told from the rest; null when there is no ink. */
export function cleanSignature(p: Pixels): Clean | "busy" | null {
  const { width: w, height: h } = p, n = w * h;
  const paper = paperOf(p);
  const dark = new Float32Array(n);
  const weak = new Uint8Array(n), strong = new Uint8Array(n), firm: number[] = [];
  for (let i = 0; i < n; i++) {
    let d = 0;
    for (let c = 0; c < 3; c++) d = Math.max(d, 1 - p.data[i * 4 + c] / Math.max(1, paper[c][i]));
    dark[i] = d;
    if (d > GRAIN) weak[i] = 1;
    if (d > FIRM) {
      strong[i] = 1;
      firm.push(d);
    }
  }
  if (!firm.length) return null;
  const kept = solidAreas(weak, strong, w, h, Math.max(4, Math.round(n * 0.00006)));
  let edge = 0;
  for (let x = 0; x < w; x++) edge += kept[x] + kept[(h - 1) * w + x];
  for (let y = 0; y < h; y++) edge += kept[y * w] + kept[y * w + w - 1];
  if (edge > MAX_EDGE_INK * 2 * (w + h)) return "busy";

  // A light pen is solid at a lower darkness than a black one.
  firm.sort((a, b) => a - b);
  const solid = Math.min(0.5, Math.max(FIRM, firm[Math.floor(firm.length * 0.8)] * 0.65));
  const alpha = new Float32Array(n);
  for (let i = 0; i < n; i++) if (kept[i]) alpha[i] = clamp01((dark[i] - GRAIN) / (solid - GRAIN));
  // The ink's own colour, averaged from the solid middles of the strokes nearby.
  const even = Math.max(2, Math.max(w, h) * 0.004);
  const middle = alpha.map((a) => (a >= 1 ? 1 : a * 1e-3));
  const weight = blur(middle, w, h, even);
  const colour = [0, 1, 2].map((c) => blur(middle.map((m, i) => m * p.data[i * 4 + c]), w, h, even));
  const soft = blur(alpha, w, h, 1);
  const data = new Uint8ClampedArray(n * 4);
  let ink = 0;
  for (let i = 0; i < n; i++) {
    // Half the softened edge, half the sharp one: smooth strokes without thickening them.
    const a = clamp01(((alpha[i] + soft[i]) / 2 - 0.08) / 0.84);
    if (a <= 0 || weight[i] <= 1e-7) continue;
    for (let c = 0; c < 3; c++) data[i * 4 + c] = colour[c][i] / weight[i];
    data[i * 4 + 3] = a * 255;
    if (a > 0.5) ink++;
  }
  const box = boxOf(data, w, h);
  if (!box) return null;
  return ink > MAX_INK * box.width * box.height ? "busy" : { width: w, height: h, data, box };
}

/** A logo's background must be at least this light (the mean of R, G and B) to be taken away. */
const MIN_LIGHT = 200;
/** This share of the picture's edge must be the one background colour. */
const MIN_PLAIN_EDGE = 0.9;

/** A logo without its plain light background, or null when it has none that can safely be taken away. */
export function cleanLogo(p: Pixels): Clean | null {
  const { width: w, height: h } = p, n = w * h;
  const back = backgroundOf(p);
  if (back[3] < 250 || (back[0] + back[1] + back[2]) / 3 < MIN_LIGHT) return null;
  const away = (i: number) => Math.max(...[0, 1, 2].map((c) => Math.abs(p.data[i * 4 + c] - back[c])));
  let plain = 0, edge = 0;
  const look = (i: number) => {
    edge++;
    if (away(i) <= 20) plain++;
  };
  for (let x = 0; x < w; x++) {
    look(x);
    look((h - 1) * w + x);
  }
  for (let y = 0; y < h; y++) {
    look(y * w);
    look(y * w + w - 1);
  }
  if (plain < MIN_PLAIN_EDGE * edge) return null;

  const weak = new Uint8Array(n), strong = new Uint8Array(n);
  for (let i = 0; i < n; i++) {
    const d = away(i);
    if (d > 16) weak[i] = 1;
    if (d > 40) strong[i] = 1;
  }
  const kept = solidAreas(weak, strong, w, h, Math.max(4, Math.round(n * 0.00002)));
  const data = new Uint8ClampedArray(n * 4);
  for (let i = 0; i < n; i++) {
    if (!kept[i]) continue;
    // Solid from 150 away; never clearer than the colour can be put back from exactly.
    let a = clamp01((away(i) - 16) / 134);
    for (let c = 0; c < 3; c++) {
      const v = p.data[i * 4 + c], b = back[c];
      a = Math.max(a, v < b ? (b - v) / b : v > b ? (v - b) / (255 - b) : 0);
    }
    for (let c = 0; c < 3; c++) data[i * 4 + c] = (p.data[i * 4 + c] - (1 - a) * back[c]) / a;
    data[i * 4 + 3] = a * 255;
  }
  const box = boxOf(data, w, h);
  return box && { width: w, height: h, data, box };
}
