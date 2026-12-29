-- #934: the unit (UQC) Amazon states in its own Ready-to-File GSTR-1 workbook (HSN Summary sheet), kept with the summary
-- when the whole sheet states exactly one. Its sales reports have no unit. Empty for Flipkart's report, which states none,
-- and for summaries read before this. Forward-only and additive.
alter table imports.marketplace_summaries add column unit text check (unit is null or unit ~ '^[A-Z]{2,8}$');
