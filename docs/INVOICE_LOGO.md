# Invoice logo (#613, D-142)

Product spec for the optional business logo on invoices, credit notes and debit notes. Requested by Pankaj on 2026-12-07
as one of the pre-launch market gaps: every competing billing app prints the seller's logo. Built like the invoice
signature (`docs/E_SIGNATURE.md`, #601, D-138).

## What the business sees

- **Settings > Invoice logo** (a link in the "Invoices and payments" tile), shown only while the feature is switched on.
- **Add your logo:** choose a PNG or JPG. The page shows a preview on a checkered backing, so a transparent background
  shows as one. Then **Save logo**.
- **Saved:** the logo, the date saved, *Replace* and *Remove*. Owners and admins change it. Billing and CA members see it
  read-only. Support staff do not see the page.
- The page says that the logo prints on documents issued from now on, and that documents already issued keep what they
  had. Desktop and the Android app show the same page (D-132).

## What the PDF shows

The finalized document PDF's header (D-171, #759) is under the title row: the logo, the seller's name, GSTIN, PAN and
address, then the invoice details.

- **With a logo:** the logo sits at the left of the header, before the seller's name, on the first page of every copy. It is
  at most 18 mm tall and 50 mm wide and keeps its proportions. A small logo prints at its own size and is never
  enlarged.
- **Without one:** the header starts with the seller's name. The render input has no logo key at all.
- Every copy (Rule 48 originals, duplicates, triplicates) carries the same logo. The draft preview never has one.

## Rules

1. **Optional.** Nothing requires a logo, and no finalize or PDF waits on one.
2. **Issued documents never change.** Finalize records the current logo's id in the document's print snapshot
   (`print.logo_id`), like the seller's address. Replacing or removing the logo affects later documents only. A credit
   or debit note carries the logo current when the note is issued, not its invoice's.
3. **The picture is checked from its bytes:** PNG or JPEG only (the first bytes decide, not the name or a declared
   type), at most 100 KB, between 16 x 16 and 800 x 400 pixels, and square (0.9 allowed) up to 4 times as wide as tall,
   read from the file's header (`business/picture.py`, shared with the signature; #760). A logo saved under the older,
   larger limits still prints. The renderer checks type, base64 and size again before using it.
   The web page takes a file up to 5 MB, removes a plain light background (`cleanPicture.ts`, D-173; the original is
   offered too, and a logo on a dark or patterned background is left as it is), trims its empty margins, refuses a wrong shape, and redraws it on a canvas no
   larger than 720 x 360; only that is sent. This drops camera details and other
   hidden data, and keeps a transparent PNG transparent.
4. **Per business and in India.** `business.logos` is insert-only (an upload or a removal adds a new row), with
   row-level security per business, in the app's PostgreSQL in AWS Mumbai (D-094). It is not in S3 or a CDN. Audit rows
   record the type and size only.
5. **Rendering still fetches nothing.** The page names the picture by a fixed internal name (`kartaa-logo:image`). The
   renderer's fetcher hands out those checked bytes for that one name and refuses every other URL (D-042).

## Switch

`invoice.logo.enabled` (refdata, `refdata/values/invoice.yaml`) ships **false**. While it is false:

- `PUT` and `DELETE /b/{id}/logo` answer 404.
- `GET` answers `{"available": false, "logo": null}`.
- Settings shows no link.
- Finalize records no logo.

Turning it on in production is a later refdata row, after Pankaj has tried it. A document finalized while it was on
keeps its logo on its PDF if it is turned off later.

Local demo: `./demo.sh --logo` (Windows: `.\demo.ps1 -Logo`), usually with `--finalize`.

## API

| Route | Who | What |
|---|---|---|
| `GET /api/v1/b/{id}/logo` | documents.view (owner, admin, billing, CA) | `{available, logo: {content_type, width, height, saved_at, image (data URL)} \| null}` |
| `PUT /api/v1/b/{id}/logo` | owner, admin | body `{"image": "<base64 or data URL>"}`; saves a new version unless it is the same picture |
| `DELETE /api/v1/b/{id}/logo` | owner, admin | removes it for later documents |

Errors (422): `logo_missing`, `logo_unreadable`, `logo_type`, `logo_too_large`, `logo_dimensions`, `logo_shape`.

## Not in scope

- SVG logos. An SVG can carry scripts and links, and the renderer prints only checked PNG and JPEG.
- A logo on the draft preview, on GST return worksheets, or in emails.
- A logo per GSTIN or per branch, and choosing where it sits on the page.
- A brand colour on the invoice.
