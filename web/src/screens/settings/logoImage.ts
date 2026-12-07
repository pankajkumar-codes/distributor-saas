/**
 * Turns an uploaded logo into the picture the server takes (#613): redrawn on a canvas no larger than MAX_W x MAX_H,
 * which also drops anything but the pixels (camera details, hidden data), then PNG (keeping a transparent background),
 * or JPEG on white when a photo makes the PNG too big. The server checks type, size and dimensions again from the bytes.
 * The PDF prints it at most 50 mm x 18 mm, so 720 x 360 is plenty sharp.
 */
import { dataUrlBytes } from "./signatureImage";

export const MAX_W = 720;
export const MAX_H = 360;
export const MAX_BYTES = 200 * 1024;

/** The size to draw a w x h picture at so it fits MAX_W x MAX_H without stretching or enlarging it. */
export function fitLogo(w: number, h: number): { width: number; height: number } {
  const scale = Math.min(1, MAX_W / w, MAX_H / h);
  return { width: Math.max(1, Math.round(w * scale)), height: Math.max(1, Math.round(h * scale)) };
}

/** The canvas as a data URL the server will take, or null when even a JPEG is over 200 KB. */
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

/** An uploaded file redrawn to fit, as a data URL, or null if the browser can't read it as a picture. */
export async function logoFileToImage(file: File): Promise<string | null> {
  const url = URL.createObjectURL(file);
  try {
    const img = await new Promise<HTMLImageElement>((resolve, reject) => {
      const el = new Image();
      el.onload = () => resolve(el);
      el.onerror = () => reject(new Error("unreadable"));
      el.src = url;
    });
    if (img.naturalWidth < 16 || img.naturalHeight < 16) return null;
    const { width, height } = fitLogo(img.naturalWidth, img.naturalHeight);
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;
    ctx.drawImage(img, 0, 0, width, height);
    return logoCanvasToImage(canvas);
  } catch {
    return null;
  } finally {
    URL.revokeObjectURL(url);
  }
}
