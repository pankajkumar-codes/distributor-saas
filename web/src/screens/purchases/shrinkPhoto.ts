/**
 * #595: a phone photo is often 4 to 8 MB, more than the AI bill reader takes in one image (about 3.75 MB) and slow to
 * send on a mobile network. A JPEG or PNG over MAX_BYTES is redrawn as a JPEG at most MAX_SIDE pixels on its longer
 * side, which keeps the print on a bill legible. Anything else (a PDF, HEIC the browser can't draw, a small photo), or
 * any failure, sends the file unchanged: the server checks every file again whatever this did. A file over the upload
 * limit, or a picture with more pixels than MAX_PICTURE_PIXELS, is never drawn (#738): the upload box refuses the first,
 * and the server the second.
 */
import { FILE_MAX, MAX_PICTURE_PIXELS, firstBytes, readPictureSize } from "../../kit/limits";

const MAX_BYTES = 3_000_000;
const MAX_SIDE = 2400;
const QUALITY = 0.85;

export async function shrinkPhoto(file: File): Promise<File> {
  if (file.size <= MAX_BYTES || !/^image\/(jpeg|png)$/.test(file.type) || typeof createImageBitmap !== "function") return file;
  if (file.size > FILE_MAX.file) return file;
  try {
    const size = readPictureSize(await firstBytes(file, file.size));
    if (!size || size.width * size.height > MAX_PICTURE_PIXELS) return file;
    const bitmap = await createImageBitmap(file);
    const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    const ctx = canvas.getContext("2d");
    if (!ctx) return file;
    ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    bitmap.close();
    const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/jpeg", QUALITY));
    if (!blob || blob.size >= file.size) return file;
    const name = file.name.replace(/\.(jpe?g|png)$/i, "") + ".jpg";
    return new File([blob], name, { type: "image/jpeg", lastModified: file.lastModified });
  } catch {
    return file;
  }
}
