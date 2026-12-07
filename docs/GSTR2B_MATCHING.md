# GSTR-2B purchase matching (#597, D-136)

Product spec, v1, 2026-12-06. Owner: PO. The mock `docs/mocks/gstr2b-matching-mocks-v1.html` is the screen contract.
Built behind a switch that is **off** until Pankaj turns it on after testing.

## 1. Why

A seller can claim input tax credit (ITC) on a purchase only when the bill shows in their GSTR-2B (s.16(2)(aa), rule
36(4); GST CA expert, `team/program-lead/ca-purchase-itc-3b-answer-v1.md` §2). Today Kartaa records purchase bills
(D-129) but cannot say which of them the suppliers actually reported. Sellers find out late, or never, and lose credit.
Since the Invoice Management System (IMS), a seller also has to decide per supplier record: accept, reject or keep it
pending (IMS FAQ 14). Kartaa should tell them which choice their own bills support.

## 2. What the portal gives (sources)

From the portal pack (`team/gst-portal-expert/corpus/`):

- GSTR-2B is a read-only statement made on the 14th of the next month (monthly; quarterly recipients per quarter),
  from what suppliers filed in GSTR-1, GSTR-1A, IFF and GSTR-5 between the cut-off dates (2B FAQ, "When will Form
  GSTR-2B be generated?"). It can be downloaded as Excel or JSON (2B FAQ, View and Download Q3).
- Sections: ITC available (Table 3: B2B invoices, debit notes, amendments, ISD, reverse charge, imports; Part B credit
  notes) and ITC not available (Table 4), only for s.16(4) time bar or a place of supply in the supplier's state while the
  recipient is in another state (2B FAQ, ITC eligibility Q2).
- IMS: every supplier record is No action, Accepted, Rejected or Pending. No action is deemed accepted when GSTR-2B is
  made; Pending stays out of GSTR-2B and 3B; Rejected goes to "ITC rejected" (IMS FAQ 14). Reverse-charge records are not
  in IMS (IMS FAQ 17). ITC-not-available records do not flow to IMS (IMS manual, note 2). GSTR-2B can be recomputed any
  number of times before GSTR-3B is filed (IMS FAQ 26).

**JSON layout (not in the pack).** The field names Kartaa reads (`data.gstin`, `data.rtnprd`, `data.gendt`,
`data.docdata.b2b[].ctin/trdnm/inv[].inum/dt/val/pos/rev/itcavl/rsn/txval/igst/cgst/sgst/cess`, `cdnr[].nt[].ntnum/typ`,
`b2ba`/`cdnra` with `oinum`/`ontnum`) follow GSTN's published GSTR-2B JSON layout. The pack has no JSON schema
(portal expert gap list). **Checked on 2026-12-07 against a real portal download** (October 2026, `b2b` and `cdnr`
only; #609, OQ-2B-1): every invoice and note was read, dates are `dd-mm-yyyy`, amounts arrive as a mix of JSON integers
and decimals, and the parsed per-section totals equal the file's own `cpsumm` and `itcsumm` figures to the paisa. That
file also carries `irn`, `irngendate`, `srctyp` and `imsStatus` on both invoices and notes, `suptyp` on notes only,
`typ` on invoices (`R`), a top-level `chksum`, and the `itcsumm` and `cpsumm` blocks; the reader ignores all of these
(`typ` on a note is not ignored: that is where credit or debit comes from). The made-up fixture
`tests/fixtures/gstr2b/portal-shape-102026.json` keeps that exact shape. `b2ba` and `cdnra` are still unverified (the
file had no amendments), and `imsStatus` is not kept, because only `N` was seen. The reader refuses anything it does not
recognise rather than guessing (CLAUDE.md 10, 12).

## 3. Scope

In v1:

1. Upload the GSTR-2B **JSON** for a return period. The file's GSTIN must be the business's GSTIN.
2. Read B2B invoices, B2B credit and debit notes, and their amendments (`b2b`, `cdnr`, `b2ba`, `cdnra`), with each
   record's ITC availability and reason, reverse-charge mark, supplier period and filing date.
3. Count every other section (ISD, imports, ECO, and so on) and say plainly they are not matched in this version.
4. Match against confirmed purchase bills (both sections, D-129) and the supplier credit and debit notes recorded on them
   (#551).
5. Show each record's result, both sides' amounts, and a suggested IMS action.

Not in v1: the portal's Excel download (OQ-2B-2), zipped or split JSON downloads, changing the GSTR-3B worksheet (that
would change tax treatment, an approval gate), acting on the portal (no direct external API without approval), and
matching ISD or import records.

## 4. Upload rules

- One upload is one file. Same flow as purchase bills: a presigned POST, then `complete` queues a read job.
- Refused, with a plain message: not JSON, not a GSTR-2B (no `rtnprd` or `docdata`), another GSTIN, the exact same file
  already read (checksum), more records than `purchases.gstr2b.max_records`, a period that is not `MMYYYY`.
- Several uploads for the same period are all kept (insert-only, traceable to file and position). The **latest read file
  for a period is the one matched**; earlier ones show as "Replaced". A recomputed GSTR-2B is simply uploaded again.
- Every record keeps its file, section and position in the file, so a figure can be traced back.

## 5. Matching rules

Amounts are `Decimal` only (never floats; the JSON is parsed with `parse_float=Decimal`).

**Key.** Supplier GSTIN + document number + financial year of the document date. The number is folded exactly as
purchase bills fold it (spaces removed, upper case), so a GSTR-2B record and a bill that would be the same bill in
Kartaa are the same key. Invoices and debit notes in GSTR-2B match bills and debit notes; credit notes match credit
notes. An amendment matches on its revised number and is tagged "Amended" with the original number.

**Tolerance.** A tax head (taxable value, IGST, CGST, SGST, cess) matches when the two figures differ by at most
`purchases.gstr2b.match_tolerance` (refdata, product rule, provisional at Rs 1.00, CEO 2026-12-06; not a statutory
figure; GST CA expert, `team/program-lead/ca-gstr2b-matching-ims-answer-v1.md`: fine as a label, no rule sets one).
What can be claimed is always the lower of bill and GSTR-2B per head. A bill's figures are the sums of its confirmed lines.

**Results, per GSTR-2B record:**

| Result | When | Suggested IMS action |
|---|---|---|
| Matched | key found, every head within tolerance, same date, same tax type | Accept. No action also counts as accepted when GSTR-2B is made. |
| Date differs | key found, heads within tolerance, dates differ | Accept if it is the same bill; ask the supplier to correct the date. |
| Amounts differ | key found, a head outside tolerance, or IGST on one side and CGST + SGST on the other (never matched) | GSTR-2B tax higher: Keep pending and ask the supplier to correct it; if accepted, only the bill's tax is claimed (lower 4(A)(5) or reverse the extra in 4(B)(2)). Lower: claim only the GSTR-2B figure now; the supplier can amend upwards and the rest is claimable until 30 November after the year. Tax type differs: Keep pending. |
| Possible match | no key match; same supplier and FY, numbers equal after also dropping punctuation and leading zeros, heads within tolerance | Check the number. If it is the same bill, correct it in Kartaa or ask the supplier. Never matched automatically. |
| Only in GSTR-2B | no bill in Kartaa | Keep pending (the safe choice) while you find the bill, then add it under Purchases. If you never bought this, Reject. Leaving it as No action claims its ITC. |
| Credit note | matched / differs or only in GSTR-2B | Matched: Accept (it lowers ITC, as it should). Otherwise ask the supplier; reject only a wrong note, because rejecting puts the tax back on the supplier. Pending is not allowed for some notes. |
| ITC not available | `itcavl = N` | Not in IMS. GSTR-2B shows no ITC for it, with the portal's reason (place of supply, or s.16(4) time bar). |
| Reverse charge | `rev = Y` (shown as a tag on any of the above) | Not in IMS. Pay the tax in GSTR-3B 3.1(d) before claiming. |

**Bills not in GSTR-2B.** Confirmed bills (and supplier notes) dated on or before the end of the period, from the start
of the previous financial year, whose key is in no current (latest) GSTR-2B file the business has uploaded. Suggested
action: ask the supplier to file it in GSTR-1, GSTR-1A or IFF; claim the credit in the month it shows (rule 36(4)).

**ITC at risk** (the headline figure) = the bill tax of: bills not in GSTR-2B, records with ITC not available, and the
part of a bill's tax above the GSTR-2B figure where amounts differ.

The screen also warns that IMS actions lock when GSTR-3B is filed, that actions after the 14th need GSTR-2B to be
recomputed, and, for an amendment, that the original must be acted on first when it is in another period. Partial
reversal of credit notes is not in our FAQ copy and is not built. Composition sellers are not modelled in Kartaa yet
(no setting), so the hints show for everyone; quarterly filers upload their quarter's GSTR-2B (GSTR-2BQ).

Kartaa only suggests. The screen says "Check with your CA before rejecting" and never claims eligibility (CA answer
§2: "the app never claims eligibility").

## 6. Screen (mock is the contract)

`/b/{id}/gstr2b`, linked from the Purchase invoices page head ("Match with GSTR-2B") only when the switch is on.

- Upload box (JSON), with the portal path to the download.
- Period list: each uploaded period, latest file, uploaded on, and "Replaced" for older files.
- For the chosen period: four counts (Matched, Need a look, Only in GSTR-2B, Bills not in GSTR-2B) and ITC at risk in
  rupees; a note for sections not matched yet.
- Filter chips: Need a look (default), Matched, All. A table: supplier (name, GSTIN), document (number, date, tags:
  Credit note, Debit note, Amended, Reverse charge), GSTR-2B tax, your bill's tax (links to the bill), result chip, and
  "On IMS" action text. A row whose amounts differ shows the heads that differ.
- Same screens on Android (D-132): no layout of its own.

## 7. Roles and tenancy

Owner and admin upload (`uploads.create`); the CA also reads (`uploads.view`); everyone else gets 404. Every table has
row-level security on `business_id`, every query filters by the principal's business, and cross-tenant tests cover each
route. While `purchases.gstr2b.enabled` is false every route answers 404.

## 8. Feature switch

- Refdata `purchases.gstr2b.enabled`, boolean, shipped `"false"`.
- Demo: `./demo.sh --gstr2b` (Windows: `.\demo.ps1 -Gstr2b`) turns it on in the demo database only, and a masked
  sample file `demo/samples/gstr2b-sample.json` (made-up GSTINs) can be uploaded to try it.
- Production: add a later-dated refdata row with `"true"` (refdata values are never edited in place), merged after
  Pankaj's test.

## 9. Acceptance criteria and tests

Those of #597, plus: the reader refuses unknown shapes; a re-upload for the same period replaces it for matching and keeps
the old file; a bill matched in an earlier period's GSTR-2B is not listed as missing in a later one; every result in
§5 has a unit test; cross-tenant and role tests per route; web tests for the hidden link and each result chip.

## 10. Open questions

- **OQ-2B-1 (Pankaj): answered 2026-12-07 for `b2b` and `cdnr`** (#609), from a real October 2026 download read locally and never committed. Still open: `b2ba`/`cdnra`, and `imsStatus` values other than `N`.
- **OQ-2B-2 (Pankaj):** the same month's Excel download, to add Excel upload.
- **OQ-2B-3 (CA expert): answered 2026-12-06.** Rs 1.00 per head is fine as a label; never match IGST against CGST + SGST.
- **OQ-2B-4 (Pankaj, later):** a composition-scheme setting, so the IMS hints can be hidden for composition sellers.
