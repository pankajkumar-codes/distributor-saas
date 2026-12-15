import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Field } from "../../src/kit/Field";
import { FILE_MAX, MB, fileProblem, pictureProblem, readPictureSize, sizeWords } from "../../src/kit/limits";
import { shrinkPhoto } from "../../src/screens/purchases/shrinkPhoto";

/** A PNG's first 24 bytes: the signature and the IHDR chunk with its width and height. */
function pngHead(width: number, height: number): Uint8Array<ArrayBuffer> {
  const b = new Uint8Array(24);
  b.set([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 0, 0, 13, 0x49, 0x48, 0x44, 0x52]);
  new DataView(b.buffer).setUint32(16, width);
  new DataView(b.buffer).setUint32(20, height);
  return b;
}

/** A JPEG with an APP1 block (camera details) before its start-of-frame. */
function jpegHead(width: number, height: number): Uint8Array<ArrayBuffer> {
  const app1 = [0xff, 0xe1, 0x00, 0x06, 1, 2, 3, 4];
  const sof = [0xff, 0xc0, 0x00, 0x11, 8, height >> 8, height & 0xff, width >> 8, width & 0xff, 3, 1, 0x22, 0, 2, 0x11, 1, 3, 0x11, 1];
  return new Uint8Array([0xff, 0xd8, ...app1, ...sof, 0xff, 0xd9]);
}

/** A File that reports `size` bytes without holding them. */
function sized(name: string, size: number, head: Uint8Array<ArrayBuffer> = new Uint8Array(1)): File {
  const f = new File([head], name);
  Object.defineProperty(f, "size", { value: size });
  return f;
}

describe("file limits (#738)", () => {
  it("says what is wrong with a picked file, or nothing when it can be sent", () => {
    const rule = { maxBytes: FILE_MAX.file, endings: [".csv", ".xlsx"], typeWords: "a CSV or Excel file" };
    expect(fileProblem(sized("report.xlsx", 5 * MB), rule)).toBeUndefined();
    expect(fileProblem(sized("report.pdf", 10), rule)).toBe("Choose a CSV or Excel file.");
    expect(fileProblem(new File([], "report.csv"), rule)).toBe("That file is empty.");
    expect(fileProblem(sized("REPORT.CSV", 300 * MB), rule)).toBe("That file is 300 MB. The most you can upload here is 20 MB.");
    expect(fileProblem(sized("anything", 20 * MB), { maxBytes: FILE_MAX.file })).toBeUndefined(); // exactly the limit
  });

  it("writes sizes the way people read them", () => {
    expect(sizeWords(2 * MB)).toBe("2 MB");
    expect(sizeWords(1.5 * MB)).toBe("1.5 MB");
    expect(sizeWords(300 * 1024)).toBe("300 KB");
  });

  it("reads a PNG's and a JPEG's size from their first bytes, and nothing else", () => {
    expect(readPictureSize(pngHead(600, 200))).toEqual({ type: "png", width: 600, height: 200 });
    expect(readPictureSize(jpegHead(4000, 3000))).toEqual({ type: "jpeg", width: 4000, height: 3000 });
    expect(readPictureSize(new TextEncoder().encode("%PDF-1.7 not a picture"))).toBeNull();
    expect(readPictureSize(new Uint8Array([0xff, 0xd8, 0xff, 0xd9]))).toBeNull(); // a JPEG with no frame
  });

  it("refuses a signature or logo that is not a picture, too big, or has too many pixels, before drawing it", async () => {
    expect(await pictureProblem(new File([pngHead(600, 200)], "sig.png"), "signature")).toBeUndefined();
    expect(await pictureProblem(new File([jpegHead(4000, 3000)], "sig.jpg"), "signature")).toBeUndefined();
    expect(await pictureProblem(new File(["%PDF-1.7"], "sig.jpg"), "signature")).toBe("Use a PNG or JPG picture of your signature.");
    expect(await pictureProblem(sized("big.jpg", 40 * MB, jpegHead(100, 100)), "logo")).toBe("That picture is 40 MB. Choose one under 10 MB.");
    // A plain 30000 x 30000 PNG is only a few KB on disk but would need gigabytes to draw.
    expect(await pictureProblem(new File([pngHead(30000, 30000)], "bomb.png"), "logo")).toBe(
      "That picture is 30000 x 30000 pixels, too big to fit here. Use a smaller picture of your logo.",
    );
    expect(await pictureProblem(new File([], "empty.png"), "logo")).toBe("That file is empty.");
  });

  it("never asks the browser to redraw a bill photo with too many pixels", async () => {
    const head = pngHead(30000, 30000);
    const huge = new File([head, new Uint8Array(4_000_000)], "bill.png", { type: "image/png" });
    const draw = vi.fn();
    vi.stubGlobal("createImageBitmap", draw);
    try {
      expect(await shrinkPhoto(huge)).toBe(huge);
      expect(draw).not.toHaveBeenCalled();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("gives every text box a limit when the screen sets none", () => {
    render(
      <>
        <Field label="Note" />
        <Field label="Email" type="email" />
        <Field label="Password" type="password" />
        <Field label="Name" maxLength={200} />
      </>,
    );
    expect(screen.getByLabelText("Note")).toHaveAttribute("maxlength", "500");
    expect(screen.getByLabelText("Email")).toHaveAttribute("maxlength", "254");
    expect(screen.getByLabelText("Password")).toHaveAttribute("maxlength", "1024");
    expect(screen.getByLabelText("Name")).toHaveAttribute("maxlength", "200");
  });
});
