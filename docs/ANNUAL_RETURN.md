# Annual return (GSTR-9) preparation (#706)

Product spec, v1, 2026-12-14. Owner: PO. The mock `docs/mocks/annual-return-mocks-v1.html` is the screen contract.
Built behind a switch that is **off** until Pankaj turns it on after testing.

## 1. Why

Pankaj, 2026-12-14: uploaded files should be deleted only after the annual GST filing, and Kartaa should support that
filing. Kartaa prepares GSTR-1 and GSTR-3B month by month but has nothing for the year. A seller who must file GSTR-9
today adds up twelve months by hand, and a seller who need not file has no way to tell Kartaa so.

## 2. The rules, and how sure we are

| Rule | Source | Status |
|---|---|---|
| GSTR-9 is due 31 December after the financial year; extensions come by notification and can be for one state | CGST rule 80(1), 80(1A), 80(1B); GST CA expert, `team/program-lead/ca-annual-return-due-date-answer-v1.md` | Expert confirmed |
| Records are kept 72 months from the annual return due date; the duty is the registered person's | CGST s.35, s.36; same answer | Expert confirmed |
| Every GSTR-1/IFF and GSTR-3B of the year must be filed before GSTR-9 can be filed; the return is per GSTIN | Portal FAQ on GSTR-9, Q9, Q15, Q16 (`team/gst-portal-expert/GSTR9-annual-return.md`) | Portal expert, from the tutorial pack |
| The portal pre-fills Tables 4 and 5 (editable) and 6A, 8A and 9 (locked, except Table 9 tax payable). Table 17 (HSN of outward supplies) is typed by the taxpayer and the portal will not compute liabilities without it. A filed GSTR-9 cannot be revised | Portal FAQ Q19-21, Q32, Q46; manual 13, 14.11, A.12 | Portal expert, from the tutorial pack |
| Aggregate turnover up to Rs 2 crore need not file GSTR-9, from FY 2024-25 | Notification 15/2025-Central Tax, read from tax-firm summaries only | **Unverified** |
| GSTR-9A is for composition taxpayers; GSTR-9C applies above Rs 5 crore | Portal FAQ Q2, Q3; threshold from summaries | 9C threshold **unverified** |

Nothing unverified is stated to a customer as a fact. The exemption is shown as "the government has said ... check the
current notification or ask your CA", and the turnover answer is the customer's own.

## 3. Who it is for

Kartaa's customers are mostly under Rs 2 crore, so most need not file. The page therefore opens with **"Do you need
to file?"**, and "not required" is a complete, recorded outcome, not a dead end. Composition sellers (GSTR-9A) and
GSTR-9C are not supported and the page says so.

## 4. Scope

In v1, per GSTIN and financial year (April to March):

1. **Do you need to file?** The owner picks one: turnover across all GSTINs of the PAN was up to the limit, or above
   it. Kartaa shows the taxable value it holds for the year as a hint, and says it cannot see other GSTINs, exempt
   supplies or months filed elsewhere.
2. **Are the year's returns filed?** Twelve months, each with its GSTR-1 (or IFF and quarterly GSTR-1) and GSTR-3B
   status in Kartaa: filed, not filed, or not in Kartaa (before the business joined).
3. **Worksheet.** The GSTR-9 figures Kartaa can add up from the year's *filed* returns, each traceable to its months:
   - Table 4A, 4B, 4I, 4J and the Table 4 total, from the GSTR-1 as filed (the lock snapshot);
   - Table 6A and Table 7 total, from the GSTR-3B worksheet entries (Table 4A and 4B);
   - Table 9 tax payable by head, from the GSTR-3B worksheet (Table 3.1);
   - Table 17, HSN summary of outward supplies, the year's GSTR-1 Table 12 rows added per HSN, UQC and rate.
   Every other table is listed as "fill this on the portal", with why. The seller compares Kartaa's figures with the
   portal's pre-filled ones; a difference means a month was filed differently from Kartaa's books.
4. **Record the outcome**: filed (date and ARN) or not required (the turnover answer). Recorded once per year,
   audited, and changed only by a new dated record with a reason (rule 9: no silent change).
5. Download the worksheet as Excel: the same figures, numbers and text only, with what was left out listed at the top.

Not in v1: a file for the GSTR-9 offline tool (no published layout is on file), typed cells for Tables 5 to 16,
GSTR-9A, GSTR-9C, late fee, filing on the portal, and any change to GSTR-1 or GSTR-3B.

## 5. Table mapping (all **unverified** until the GST CA expert confirms; rule 12)

| GSTR-9 | Kartaa figure | Not known to Kartaa |
|---|---|---|
| 4A B2C | GSTR-1 B2CS + B2CL, with consumer credit and debit notes (CDNUR) netted | |
| 4B B2B | GSTR-1 B2B | |
| 4C to 4G | none | exports, SEZ, advances, reverse-charge inward |
| 4I, 4J | credit notes and debit notes to registered buyers (CDNR) | |
| 4K, 4L | none | amendments |
| 5 | none | exempt, nil-rated, non-GST |
| 6A | sum of GSTR-3B Table 4A as entered in Kartaa | |
| 6B to 6M | none | inputs / capital goods / services split |
| 7 | sum of GSTR-3B Table 4B, total only | split by rule |
| 8A | none | from GSTR-2B on the portal |
| 9 payable | sum of GSTR-3B Table 3.1(a) + (b) + (d) tax by head | paid in cash and through ITC |
| 10 to 16 | none | next-year corrections, refunds, demands |
| 17 | GSTR-1 Table 12 rows of the year, per HSN, UQC and rate | |
| 18 | none | HSN of inward supplies |

GST CA expert, 2026-12-14 (`team/program-lead/ca-gstr9-mapping-answer-v1.md`): the 4A / 4I split, 6A, the Table 7
total, Table 9 payable as 3.1(a) + (b) + (d), and Table 17 from Table 12 are right; marketplace sales never go in 4G1;
6A, 8A and Table 9 are checks beside the portal's locked figures, so the worksheet is a check that explains
differences, not the source of the return; no table is labelled "optional" (not in the documents). The GSTR-9 form
and its instructions are not in the expert's documents, so the points resting on form wording are from memory: the
mapping stays **provisional** until the form text or a human CA confirms it.

The worksheet prints each mapping's status beside the table. When the expert confirms a mapping, only its status
changes; when the expert corrects one, the builder version changes with it.

## 6. What is counted

- Only returns marked filed in Kartaa count. A month that is open, unlocked, skipped or missing is listed under
  "not counted" and its figures are left out, never estimated.
- A GSTR-1 counts as its latest lock snapshot (what was filed). A GSTR-3B counts as its latest saved entries and
  worksheet version at the time it was marked filed.
- A return filed outside Kartaa with no worksheet contributes nothing to Tables 6, 7 and 9 and is listed.
- Money is Decimal, added without re-rounding, and the totals equal the sum of the months to the paisa.

## 7. Outcome and due date

- Due date: `annual.gstr9.due_month_day` (31 December after the year), or an extension row
  `annual.gstr9.due.extension.fyYYYY_YY` (all states) or the same with `.state_CODE` (one state wins). None is
  shipped: we do not invent extensions.
- Exemption limit: `annual.gstr9.exempt_turnover_limit`, provisional (unverified), valid from FY 2024-25.
- The turnover answer and an outcome can be recorded once the year has ended. "Filed" needs the filing date (not before 1 April after the
  year, not in the future) and the ARN (not empty; format not checked, the portal pack does not document it).
- Marking "filed" while some months are not marked filed in Kartaa is allowed with a warning, because those months
  may have been filed outside Kartaa; the outcome records how many were not counted.
- An outcome is undone only by "Reopen" with a reason; both stay in the history.

## 8. Uploaded files (part 4)

Pankaj's rule: a file is deleted after the annual return for the year it covers. Chosen by Pankaj on 2026-12-14:
deletable when the year's outcome is recorded **and** the due date plus `annual.uploads.delete_grace_days` (30) has
passed, with emails 30 and 7 days before (GST CA expert), a "keep my files" hold for a seller with an open notice or
case, and the two-year age rule of #704 as the backstop. No provision puts the s.35/s.36 duty on Kartaa (same
answer); the customer is told that the law makes them keep their own records for 72 months, exempt or not, so they
should download first (Settings > Your data, #699).

## 9. Permissions, switch, audit

- Switch: refdata `filing.gstr9.enabled`, shipped false. Off: every route is a 404 and no menu entry shows.
- Read (`returns.prepare`): owner, admin, CA. Answer the turnover question or record an outcome (`returns.lock`):
  the roles that mark a monthly return filed. Reopen (`returns.unlock`): the owner.
- Audit: `annual_return.turnover_declared`, `annual_return.filed`, `annual_return.not_required`,
  `annual_return.reopened`.

## 10. Open questions

- OQ-AR-1: every mapping in §5 (GST CA expert, then a human CA before paid launch).
- OQ-AR-2: Notification 15/2025-CT and 16/2025-CT text (exemption, FY 2024-25 table changes) from the official source.
- OQ-AR-3: which tables are optional for the year being prepared.
- OQ-AR-4: the GSTR-9 offline tool layout, if a file is wanted later.
- OQ-AR-5: answered by Pankaj on 2026-12-14 (§8).
