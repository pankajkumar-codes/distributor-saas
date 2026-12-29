-- #943: whether Amazon's own Ready-to-File GSTR-1 workbook lists no sale and no note to a registered buyer (its B2B and B2B
-- CN sheets are both there and both without a row). GSTR-1 then doesn't ask for Amazon's B2B report. Empty when the file
-- can't tell (Flipkart's report), and for a summary read before this until its file is read again (D-218), which fills it in
-- as it does the unit. Forward-only and additive.
alter table imports.marketplace_summaries add column no_b2b boolean;
grant update (no_b2b) on imports.marketplace_summaries to app_rw;
