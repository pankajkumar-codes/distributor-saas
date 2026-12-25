/**
 * Turns an uploaded logo into the picture the server takes (#613): redrawn on a canvas no larger than MAX_W x MAX_H,
 * which also drops anything but the pixels (camera details, hidden data), then PNG (keeping a transparent background),
 * or JPEG on white when a photo makes the PNG too big. The server checks type, size and dimensions again from the bytes.
 * The PDF prints it at most 50 mm x 18 mm, so 720 x 360 is plenty sharp. Since #760 the empty margins are trimmed first
 * and a logo taller than it is wide (a portrait photo) is refused (pictureShape.ts).
 * A plain light background is removed (D-173, cleanPicture.ts), and the logo as it was is offered beside it.
 */
import { cleanLogo } from "./cleanPicture";
import { LOGO_SHAPE, LOGO_SHAPE_PROBLEM, backgroundOf, inkBox, shapeOk, withMargin } from "./pictureShape";
import { cleanToPng, dataUrlBytes, loadPicture, lookAt, scaleBox, type Prepared } from "./signatureImage";

export const MAX_W = 720;
export const MAX_H = 360;
/** The background is removed from a copy at most this many pixels on its longer side. */
const CLEAN_AT = 1440;
export const MAX_BYTES = 100 * 1024; // #760: was 200 KB; the server's business.logo.MAX_BYTES

/** The size to draw a w x h picture at so it fits MAX_W x MAX_H without stretching or enlarging it. */
export function fitLogo(w: number, h: number): { width: number; height: number } {
  const scale = Math.min(1, MAX_W / w, MAX_H / h);
  return { width: Math.max(1, Math.round(w * scale)), height: Math.max(1, Math.round(h * scale)) };
}

/** The canvas as a data URL the server will take, or null when even a JPEG is over 100 KB. */
export function logoCanvasToImage(canvas: HTMLCanvasElement): string | null {
  const png = canvas.toDataURL("image/png");
  if (png.startsWith("data:image/png") && dataUrlBytes(png) <= MAX_BYTES) return png;
  const flat = document.createElement("canvas");
  flat.width = canvas.width;
  flat.height = canvas.height;
  const ctx = flat.getContext("2d");
  if (!ctx) return null;
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, flat.width, flat.height);
  ctx.drawImage(canvas, 0, 0);
  for (const quality of [0.9, 0.8, 0.65]) {
    const jpeg = flat.toDataURL("image/jpeg", quality);
    if (jpeg.startsWith("data:image/jpeg") && dataUrlBytes(jpeg) <= MAX_BYTES) return jpeg;
  }
  return null;
}

const unreadable = { problem: "Use a PNG or JPG picture of your logo, at least 16 x 16 pixels." };

/**
 * An uploaded logo made ready to send, or the problem in words: without its plain light background, with the logo as it
 * was as `original`; or only as it was when it has no such background (see cleanLogo).
 */
export async function logoFileToImage(file: File): Promise<Prepared> {
  const img = await loadPicture(file);
  if (!img || img.naturalWidth < 16 || img.naturalHeight < 16) return unreadable;
  const original = trimmedLogo(img);
  const looked = lookAt(img, img.naturalWidth, img.naturalHeight, CLEAN_AT);
  const clean = looked && cleanLogo(looked.pixels);
  // The same shape rule as the original's, on the artwork with its margin.
  const m = clean ? 2 * Math.round(Math.max(clean.box.width, clean.box.height) * 0.02) : 0;
  if (looked && !clean && "image" in original && backgroundOf(looked.pixels)[3] >= 32) return { ...original, notCleaned: true };
  if (!clean || clean.box.width < 16 || clean.box.height < 16 || !shapeOk(clean.box.width + m, clean.box.height + m, LOGO_SHAPE)) return original;
  const image = cleanToPng(clean, 0.02, LOGO_SHAPE, { width: MAX_W, height: MAX_H }, MAX_BYTES);
  if (!image) return original;
  return "image" in original ? { image, original: original.image } : { image };
}

/** A logo with its background, trimmed to its content, checked for shape and fitted. */
function trimmedLogo(img: HTMLImageElement): Prepared {
  const looked = lookAt(img, img.naturalWidth, img.naturalHeight);
  if (!looked) return unreadable;
  const { box } = inkBox(looked.pixels);
  const crop = box
    ? scaleBox(withMargin(box, looked.pixels.width, looked.pixels.height, 0.02), looked.scale, img.naturalWidth, img.naturalHeight)
    : { x: 0, y: 0, width: img.naturalWidth, height: img.naturalHeight };
  if (!shapeOk(crop.width, crop.height, LOGO_SHAPE)) return { problem: LOGO_SHAPE_PROBLEM };
  if (crop.width < 16 || crop.height < 16) return unreadable;
  const { width, height } = fitLogo(crop.width, crop.height);
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  if (!ctx) return unreadable;
  ctx.drawImage(img, crop.x, crop.y, crop.width, crop.height, 0, 0, width, height);
  const image = logoCanvasToImage(canvas);
  return image ? { image } : { problem: "That logo is too detailed to fit in 100 KB. Use a plainer picture of your logo." };
}
