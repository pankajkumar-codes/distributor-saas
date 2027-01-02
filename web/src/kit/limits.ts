/**
 * Limits on what a person can pick or type, checked in the browser before anything is sent (#738).
 *
 * The server checks every one of these again and its answer wins; these copies only let the screen say so at once,
 * and keep a huge picture from being drawn in the browser at all. Keep them equal to the server's:
 * - files: refdata imports.max_file_bytes, imports.bundle.max_total_bytes, catalog.import.max_bytes
 * - text: the maxLength each field has in app/openapi.json
 */

export const MB = 1024 * 1024;

/** The most bytes in one picked file, by kind of upload. */
export const FILE_MAX = {
  /** A marketplace report, own-invoice file, purchase bill, GSTR-2B JSON or payout file (imports.max_file_bytes). */
  file: 20 * MB,
  /** A zip of several reports (imports.bundle.max_total_bytes). */
  zip: 100 * MB,
  /** A product list to import (catalog.import.max_bytes). */
  productImport: 2 * MB,
  /**
   * A signature or logo picture as picked (#760: was 10 MB; 5 MB still takes a phone photo). It is trimmed and shrunk
   * in the browser and only the fitted picture is sent: at most 50 KB for a signature, 100 KB for a logo.
   */
  picture: 5 * MB,
} as const;

/** The most pixels a picture may have before the browser is asked to draw it (about a 50 megapixel photo). */
export const MAX_PICTURE_PIXELS = 50_000_000;

/** The most characters in each kind of text box: the server's own maxLength for the field. */
export const TEXT_MAX = {
  /** The default for any box not listed: no field the server takes is longer except those below. */
  default: 500,
  email: 254,
  password: 1024,
  name: 200,
  addressLine: 200,
  /** Ship-to and cash-buyer details on an invoice (the draft keeps up to 300). */
  shipText: 300,
  city: 100,
  pin: 6,
  gstin: 15,
  /** A GSTIN the server cleans itself (spaces, lower case) before checking it. */
  gstinTyped: 40,
  hsn: 8,
  /** The quantity of a held invoice line: 9 digits, a point and 3 more (#955). */
  quantity: 13,
  /** A unit code (UQC) typed for a new product. */
  uqc: 8,
  /** A purchase line or bill unit as printed. */
  unit: 40,
  /** A supplier name or purchase line name (the purchase screen keeps 120). */
  purchaseText: 120,
  /** A place of supply as read from an invoice. */
  place: 60,
  productCode: 40,
  barcode: 64,
  /** A product's company (brand), #989. */
  company: 100,
  amount: 24,
  reason: 500,
  longReason: 2000,
  arn: 32,
  invoiceNumber: 16,
  docNumber: 40,
  phone: 20,
  search: 100,
} as const;

/** 1.5 MB, 300 KB, 12 bytes. */
export function sizeWords(bytes: number): string {
  if (bytes >= MB) return `${(bytes / MB).toFixed(bytes % MB === 0 ? 0 : 1)} MB`;
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${bytes} bytes`;
}

export type FileRule = {
  maxBytes: number;
  /** Lower-case endings the file name may have, such as ".zip"; any name passes when left out. */
  endings?: readonly string[];
  /** What to choose instead, for the message: "a .zip file". */
  typeWords?: string;
};

/** What is wrong with a picked file, in words, or undefined when it can be sent. */
export function fileProblem(file: File, rule: FileRule): string | undefined {
  const name = file.name.toLowerCase();
  if (rule.endings && !rule.endings.some((e) => name.endsWith(e))) return `Choose ${rule.typeWords ?? "a different file"}.`;
  if (file.size === 0) return "That file is empty.";
  if (file.size > rule.maxBytes) return `That file is ${sizeWords(file.size)}. The most you can upload here is ${sizeWords(rule.maxBytes)}.`;
  return undefined;
}

export type PictureSize = { type: "png" | "jpeg"; width: number; height: number };

/**
 * The type and size of a PNG or JPEG read from its first bytes, without drawing it, or null for anything else.
 * A picture's file size says little about its pixels (a plain 30000 x 30000 PNG is a few KB), so this is what keeps
 * the browser from being asked to draw one too big to hold.
 */
export function readPictureSize(bytes: Uint8Array): PictureSize | null {
  const b = bytes;
  // PNG: the 8-byte signature, then the IHDR chunk with width and height as big-endian 32-bit numbers.
  if (b.length >= 24 && b[0] === 0x89 && b[1] === 0x50 && b[2] === 0x4e && b[3] === 0x47 && b[12] === 0x49 && b[13] === 0x48 && b[14] === 0x44 && b[15] === 0x52) {
    const width = ((b[16] << 24) | (b[17] << 16) | (b[18] << 8) | b[19]) >>> 0;
    const height = ((b[20] << 24) | (b[21] << 16) | (b[22] << 8) | b[23]) >>> 0;
    return width && height ? { type: "png", width, height } : null;
  }
  // JPEG: walk the markers to the first start-of-frame (SOF0..SOF15 except DHT, JPG and DAC), which holds the size.
  if (b.length >= 4 && b[0] === 0xff && b[1] === 0xd8) {
    let i = 2;
    while (i + 9 < b.length) {
      if (b[i] !== 0xff) return null;
      const marker = b[i + 1];
      if (marker === 0xff) {
        i += 1; // padding
        continue;
      }
      if (marker === 0xd8 || marker === 0x01 || (marker >= 0xd0 && marker <= 0xd7)) {
        i += 2; // markers with no length
        continue;
      }
      const length = (b[i + 2] << 8) | b[i + 3];
      if (length < 2) return null;
      if (marker >= 0xc0 && marker <= 0xcf && marker !== 0xc4 && marker !== 0xc8 && marker !== 0xcc) {
        const height = (b[i + 5] << 8) | b[i + 6];
        const width = (b[i + 7] << 8) | b[i + 8];
        return width && height ? { type: "jpeg", width, height } : null;
      }
      if (marker === 0xda || marker === 0xd9) return null; // image data or the end before any frame
      i += 2 + length;
    }
  }
  return null;
}

/** The first `n` bytes of a file (all of it when smaller). */
export async function firstBytes(file: Blob, n: number): Promise<Uint8Array> {
  const part = file.slice(0, n);
  // Blob.arrayBuffer is missing in some older browsers (and jsdom); FileReader works everywhere.
  if (typeof part.arrayBuffer === "function") return new Uint8Array(await part.arrayBuffer());
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(new Uint8Array(reader.result as ArrayBuffer));
    reader.onerror = () => reject(reader.error);
    reader.readAsArrayBuffer(part);
  });
}

/**
 * Checks a picked signature or logo before it is drawn: PNG or JPEG by its own bytes, at most FILE_MAX.picture, and at
 * most MAX_PICTURE_PIXELS. Returns the problem in words, or undefined when it is safe to draw.
 */
export async function pictureProblem(file: File, what: string): Promise<string | undefined> {
  if (file.size === 0) return "That file is empty.";
  if (file.size > FILE_MAX.picture) return `That picture is ${sizeWords(file.size)}. Choose one under ${sizeWords(FILE_MAX.picture)}.`;
  let size: PictureSize | null = null;
  try {
    // The size is in the first few bytes of a PNG; a JPEG can carry camera details first, so read the whole file
    // (at most FILE_MAX.picture) rather than guess.
    size = readPictureSize(await firstBytes(file, file.size));
  } catch {
    size = null;
  }
  if (!size) return `Use a PNG or JPG picture of your ${what}.`;
  if (size.width * size.height > MAX_PICTURE_PIXELS) {
    return `That picture is ${size.width} x ${size.height} pixels, too big to fit here. Use a smaller picture of your ${what}.`;
  }
  return undefined;
}
