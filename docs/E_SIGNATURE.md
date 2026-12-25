# Invoice signature (#601, D-138)

Product spec for the optional e-signature on invoices, credit notes and debit notes. Requested by Pankaj on 2026-12-06:
"ask the user for esignature which will be used in the invoices. But it shouldn't be mandatory and if signature is not
there it should be same as now."

## What the business sees

- **Settings > Invoice signature** (a link in the "Invoices and payments" tile), shown only while the feature is switched on.
  Mock: `team/design/esignature-601-mock.png` in the project files.
- **Add a signature:** *Draw* (a signing pad for a mouse, a finger on Android or a stylus) or *Upload a picture* (PNG or
  JPG; a photo of a signature on white paper). An upload shows the ink alone beside the original, and the person picks one
  (D-173). Save, or Clear and draw again.
- **Saved:** the signature, the date saved, *Replace* and *Remove*. Owners and admins change it; billing and CA members see
  it read-only. Support staff do not see the page.
- The page says that the signature prints on documents issued from now on and that documents already issued keep what
  they had. Desktop and the Android app show the same page (D-132).

## What the PDF shows

The finalized document PDF's signatory block (D-112) is `For <seller>`, a 12 mm space, `Authorised Signatory`.

- **With a signature:** the whole picture shrinks to fit that 12 mm space, at most 60 mm wide, aligned right, never cut.
  The block keeps its size, so nothing else on the page moves.
- **Without one:** the space stays blank (golden hashes in `renderer/tests/test_signature.py`) and the render input has no
  signature key at all.
- Every copy (Rule 48 originals, duplicates, triplicates) carries the same signature. The draft preview never has one.

## Rules

1. **Optional.** Nothing requires a signature; no finalize or PDF waits on one.
2. **Issued documents never change.** Finalize records the current signature's id in the document's print snapshot
   (`print.signature_id`), like the seller's address. Replacing or removing the signature affects later documents only.
   A credit or debit note carries the signature current when the note is issued, not its invoice's.
3. **The picture is checked from its bytes:** PNG or JPEG only (the first bytes decide, not the name or a declared type),
   at most 50 KB, between 16 x 8 and 800 x 300 pixels, and 2 to 8 times as wide as tall, read from the file's header
   (#760). A signature saved under the older, larger limits still prints. The renderer checks type, base64 and
   size again before using it. The web page takes a file up to 5 MB, refuses one that looks like a photo (not on
   light paper, or mostly not paper; only the browser checks this), removes the paper and its shadows
   (`cleanPicture.ts`, D-173; the original is offered too), trims the empty margins, widens a short one to 2:1 and
   redraws it on a canvas no larger than 600 x 200, which drops camera details and other hidden data; only that is sent.
4. **Per business and in India.** `business.signatures`, insert-only (an upload or a removal is a new row), row-level
   security per business, in the app's PostgreSQL in AWS Mumbai (D-094). Audit rows record the type and size only.
5. **Rendering still fetches nothing.** The page names the picture by a fixed internal name; the renderer's fetcher hands
   out those checked bytes for that one name and refuses every other URL (D-042).

## Switch

`invoice.signature.enabled` (refdata, `refdata/values/invoice.yaml`) ships **false**. While false: `PUT` and `DELETE
/b/{id}/signature` answer 404, `GET` answers `{"available": false, "signature": null}`, Settings shows no link, and
finalize records no signature. Turning it on in production is a later refdata row after Pankaj has tried it. A document
finalized while it was on keeps its signature on its PDF if it is turned off later.

Local demo: `./demo.sh --signature` (Windows: `.\demo.ps1 -Signature`), usually with `--finalize`.

## API

| Route | Who | What |
|---|---|---|
| `GET /api/v1/b/{id}/signature` | documents.view (owner, admin, billing, CA) | `{available, signature: {content_type, width, height, saved_at, image (data URL)} \| null}` |
| `PUT /api/v1/b/{id}/signature` | owner, admin | body `{"image": "<base64 or data URL>"}`; saves a new version unless it is the same picture |
| `DELETE /api/v1/b/{id}/signature` | owner, admin | removes it for later documents |

Errors (422): `signature_missing`, `signature_unreadable`, `signature_type`, `signature_too_large`, `signature_dimensions`, `signature_shape`.

## Not in scope

- A digital signature (DSC) under the IT Act, or an e-sign service. See OQ-SIG-1. Settings › Invoice signature and Help both say
  "It is a picture of your signature, not a digital signature" (#710). With no picture the block prints as before,
  with a blank space for a hand signature; no "computer generated, no signature needed" line is printed, because
  that is the claim OQ-SIG-1 leaves open.
- A signature per user or per document, or a company seal (D-112 deferred list). The logo is its own feature
  (`docs/INVOICE_LOGO.md`, D-142).
