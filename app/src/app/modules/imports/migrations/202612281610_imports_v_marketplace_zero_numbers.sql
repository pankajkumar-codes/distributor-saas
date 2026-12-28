-- Table 13 counts documents, not values (#916, D-217): an Amazon invoice number used by a zero-value Cancel or
-- FreeReplacement row is a document issued in the seller's series (rule 46(b): a consecutive serial number), even though
-- the row is left out of Tables 4 to 12 (A1). Published for filing: the number, the date it is dated on, the GSTIN and
-- what kind of zero row it was, from confirmed Amazon runs only. Read-only and additive: a view over existing tables.
create view imports.v_marketplace_zero_numbers with (security_invoker = true) as
select distinct ir.business_id, r.marketplace,
       coalesce(r.gstin, upper(btrim(ir.normalized ->> 'seller_gstin'))) as gstin,
       ir.normalized ->> 'txn_type' as txn_type,
       btrim(ir.normalized ->> 'invoice_number') as doc_number,
       left(ir.normalized ->> 'invoice_date', 10)::date as doc_date
from imports.import_rows ir
join imports.import_runs r on r.id = ir.run_id and r.business_id = ir.business_id
where ir.status = 'skipped_zero'
  and r.status = 'confirmed'
  and r.marketplace = 'amazon'
  and ir.normalized ->> 'txn_type' in ('Cancel', 'FreeReplacement')
  and btrim(coalesce(ir.normalized ->> 'invoice_number', '')) <> ''
  and coalesce(ir.normalized ->> 'invoice_date', '') ~ '^\d{4}-\d{2}-\d{2}';
grant select on imports.v_marketplace_zero_numbers to app_rw, app_ro;
