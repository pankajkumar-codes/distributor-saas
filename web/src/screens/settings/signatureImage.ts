/**
 * Turns a drawn or uploaded signature into the picture the server takes (#601): redrawn on a canvas no larger than
 * MAX_W x MAX_H, which also drops anything but the pixels (camera details, hidden data), then PNG, or JPEG when a photo
 * makes the PNG too big. The server checks type, size and dimensions again from the bytes.
 */
export const MAX_W = 600;
export const MAX_H = 200;
export const MAX_BYTES = 100 * 1024;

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

/** The canvas as a data URL the server will take, or null when even a JPEG is over 100 KB. */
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

/** An uploaded file redrawn to fit, as a data URL, or null if the browser can't read it as a picture. */
export async function fileToImage(file: File): Promise<string | null> {
  const url = URL.createObjectURL(file);
  try {
    const img = await new Promise<HTMLImageElement>((resolve, reject) => {
      const el = new Image();
      el.onload = () => resolve(el);
      el.onerror = () => reject(new Error("unreadable"));
      el.src = url;
    });
    const { width, height } = fitSize(img.naturalWidth, img.naturalHeight);
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;
    ctx.drawImage(img, 0, 0, width, height);
    return canvasToImage(canvas);
  } catch {
    return null;
  } finally {
    URL.revokeObjectURL(url);
  }
}
