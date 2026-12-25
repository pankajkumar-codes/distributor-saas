/**
 * Turns a drawn or uploaded signature into the picture the server takes (#601): the empty margins trimmed and a photo
 * refused (#760, pictureShape.ts), widened to at least 2:1, redrawn on a canvas no larger than MAX_W x MAX_H, which also
 * drops anything but the pixels (camera details, hidden data), then PNG, or JPEG when a photo makes the PNG too big.
 * An upload's paper and shadows are removed first (D-173, cleanPicture.ts); the picture as it was is offered beside it.
 * The server checks type, size, dimensions and shape again from the bytes.
 */
import { cleanSignature, type Clean } from "./cleanPicture";
import {
  SIGNATURE_BUSY_PROBLEM,
  SIGNATURE_EMPTY_PROBLEM,
  SIGNATURE_PHOTO_PROBLEM,
  SIGNATURE_SHAPE,
  backgroundOf,
  inkBox,
  looksLikePhoto,
  onPaper,
  padToShape,
  withMargin,
  type Box,
  type Pixels,
  type Shape,
} from "./pictureShape";

export const MAX_W = 600;
export const MAX_H = 200;
export const MAX_BYTES = 50 * 1024; // #760: was 100 KB; the server's business.signature.MAX_BYTES
/** Pictures are looked at for margins at most this many pixels on their longer side, so a big photo is quick. */
const LOOK_AT = 400;
/** The background is removed from a copy at most this many pixels on its longer side, more than the PDF can show. */
const CLEAN_AT = 1200;

/** The size to draw a w x h picture at so it fits MAX_W x MAX_H without stretching or enlarging it. */
export function fitSize(w: number, h: number): { width: number; height: number } {
  const scale = Math.min(1, MAX_W / w, MAX_H / h);
  return { width: Math.max(1, Math.round(w * scale)), height: Math.max(1, Math.round(h * scale)) };
}

/** Bytes in a base64 data URL. */
export function dataUrlBytes(url: string): number {
  const b64 = url.slice(url.indexOf(",") + 1);
  return Math.floor((b64.length * 3) / 4) - (b64.endsWith("==") ? 2 : b64.endsWith("=") ? 1 : 0);
}

/** The canvas as a data URL the server will take, or null when even a JPEG is over 50 KB. */
export function canvasToImage(canvas: HTMLCanvasElement): string | null {
  const png = canvas.toDataURL("image/png");
  if (png.startsWith("data:image/png") && dataUrlBytes(png) <= MAX_BYTES) return png;
  // A photo of a signature on paper: white background, so JPEG loses nothing that matters.
  const flat = document.createElement("canvas");
  flat.width = canvas.width;
  flat.height = canvas.height;
  const ctx = flat.getContext("2d");
  if (!ctx) return null;
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, flat.width, flat.height);
  ctx.drawImage(canvas, 0, 0);
  for (const quality of [0.85, 0.7, 0.5]) {
    const jpeg = flat.toDataURL("image/jpeg", quality);
    if (jpeg.startsWith("data:image/jpeg") && dataUrlBytes(jpeg) <= MAX_BYTES) return jpeg;
  }
  return null;
}

/**
 * A picture ready to send. `original` is it with its background, when `image` is the one without and the person can
 * choose. `notCleaned` says that a background is there and was left in place.
 */
export type Ready = { image: string; original?: string; notCleaned?: boolean };
export type Prepared = Ready | { problem: string };

/**
 * The picture's pixels at most `most` on its longer side, and how much smaller that is than the picture, or null when
 * the browser can't draw it.
 */
export function lookAt(source: CanvasImageSource, width: number, height: number, most = LOOK_AT):
  { pixels: Pixels; scale: number } | null {
  const scale = Math.min(1, most / Math.max(width, height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(width * scale));
  canvas.height = Math.max(1, Math.round(height * scale));
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  if (!ctx) return null;
  ctx.drawImage(source, 0, 0, canvas.width, canvas.height);
  return { pixels: ctx.getImageData(0, 0, canvas.width, canvas.height), scale };
}

/** A box found on the smaller look-at copy, in the picture's own pixels. */
export function scaleBox(box: Box, scale: number, width: number, height: number): Box {
  const x = Math.max(0, Math.floor(box.x / scale)), y = Math.max(0, Math.floor(box.y / scale));
  return {
    x, y,
    width: Math.min(width, Math.ceil((box.x + box.width) / scale)) - x,
    height: Math.min(height, Math.ceil((box.y + box.height) / scale)) - y,
  };
}

/**
 * A drawn or uploaded signature made ready to send: trimmed to its ink with a small margin, refused when it looks like
 * a photo (`photo`, for uploads: a drawn one is ink on a clear pad), widened with its own background to at least
 * 2:1 (or heightened past 8:1), and fitted to MAX_W x MAX_H.
 */
export function prepareSignature(source: CanvasImageSource, width: number, height: number, photo: boolean): Prepared {
  const looked = lookAt(source, width, height);
  if (!looked) return { problem: SIGNATURE_EMPTY_PROBLEM };
  const { box } = inkBox(looked.pixels);
  if (!box) return { problem: SIGNATURE_EMPTY_PROBLEM };
  if (photo && looksLikePhoto(looked.pixels)) return { problem: SIGNATURE_PHOTO_PROBLEM };
  const crop = scaleBox(withMargin(box, looked.pixels.width, looked.pixels.height), looked.scale, width, height);
  const padded = padToShape(crop.width, crop.height, SIGNATURE_SHAPE);
  const out = fitSize(padded.width, padded.height);
  const k = out.width / padded.width;
  const canvas = document.createElement("canvas");
  canvas.width = out.width;
  canvas.height = out.height;
  const ctx = canvas.getContext("2d");
  if (!ctx) return { problem: SIGNATURE_EMPTY_PROBLEM };
  const [r, g, b, a] = backgroundOf(looked.pixels);
  if (a >= 32) {
    ctx.fillStyle = `rgb(${r}, ${g}, ${b})`;
    ctx.fillRect(0, 0, canvas.width, canvas.height);
  }
  const w = crop.width * k, h = crop.height * k;
  ctx.drawImage(source, crop.x, crop.y, crop.width, crop.height, (canvas.width - w) / 2, (canvas.height - h) / 2, w, h);
  const image = canvasToImage(canvas);
  return image ? { image } : { problem: "That picture is too detailed to fit in 50 KB. Use a plainer picture of your signature." };
}

/**
 * A picture without its background as a transparent PNG: its box with a clear margin, padded to `shape`, at most
 * `size`. When the PNG is over `maxBytes` it is drawn smaller, since a JPEG would bring a background back; null when
 * even that is too big.
 */
export function cleanToPng(clean: Clean, margin: number, shape: Shape, size: { width: number; height: number }, maxBytes: number):
  string | null {
  const whole = document.createElement("canvas");
  whole.width = clean.width;
  whole.height = clean.height;
  whole.getContext("2d")?.putImageData(new ImageData(clean.data, clean.width, clean.height), 0, 0);
  const { box } = clean;
  const m = Math.round(Math.max(box.width, box.height) * margin);
  const padded = padToShape(box.width + 2 * m, box.height + 2 * m, shape);
  const fit = Math.min(1, size.width / padded.width, size.height / padded.height);
  for (const smaller of [1, 0.85, 0.7, 0.55]) {
    const k = fit * smaller;
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(padded.width * k));
    canvas.height = Math.max(1, Math.round(padded.height * k));
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;
    ctx.imageSmoothingQuality = "high";
    const w = box.width * k, h = box.height * k;
    ctx.drawImage(whole, box.x, box.y, box.width, box.height, (canvas.width - w) / 2, (canvas.height - h) / 2, w, h);
    const png = canvas.toDataURL("image/png");
    if (png.startsWith("data:image/png") && dataUrlBytes(png) <= maxBytes) return png;
  }
  return null;
}

/** A picked file as a loaded picture, or null if the browser can't read it. */
export async function loadPicture(file: File): Promise<HTMLImageElement | null> {
  const url = URL.createObjectURL(file);
  try {
    return await new Promise<HTMLImageElement>((resolve, reject) => {
      const el = new Image();
      el.onload = () => resolve(el);
      el.onerror = () => reject(new Error("unreadable"));
      el.src = url;
    });
  } catch {
    return null;
  } finally {
    URL.revokeObjectURL(url);
  }
}

/**
 * An uploaded signature made ready to send, or the problem in words: the ink alone, with the picture as it was as
 * `original`. A picture whose background is already clear is only trimmed and fitted.
 */
export async function fileToImage(file: File): Promise<Prepared> {
  const img = await loadPicture(file);
  if (!img || !img.naturalWidth || !img.naturalHeight) return { problem: "Use a PNG or JPG picture of your signature." };
  const { naturalWidth: width, naturalHeight: height } = img;
  const looked = lookAt(img, width, height, CLEAN_AT);
  if (!looked) return { problem: SIGNATURE_EMPTY_PROBLEM };
  if (backgroundOf(looked.pixels)[3] < 32) return prepareSignature(img, width, height, true);
  if (!onPaper(looked.pixels)) return { problem: SIGNATURE_PHOTO_PROBLEM };
  const clean = cleanSignature(looked.pixels);
  if (!clean) return { problem: SIGNATURE_EMPTY_PROBLEM };
  if (clean === "busy") return { problem: SIGNATURE_BUSY_PROBLEM };
  const image = cleanToPng(clean, 0.04, SIGNATURE_SHAPE, { width: MAX_W, height: MAX_H }, MAX_BYTES);
  const original = prepareSignature(img, width, height, true);
  if (!image) return original;
  return "image" in original ? { image, original: original.image } : { image };
}
