-- filing.v_supply_lines carries a marketplace document's operator GSTIN and marketplace name (D-127, issue #544, slice D3).
-- The view contract v1 columns and their order are unchanged (the two columns were already in it, null until now), so
-- this is a replacement of the same view, not a v2. Additive: nothing else changes.
create or replace view filing.v_supply_lines with (security_invoker = true) as
select source_kind, source_id, source_ref, gstin, return_instance_id, return_period, doc_date, doc_number,
       doc_kind, supply_class, counterparty_gstin, counterparty_name, pos_state_code, rate, hsn, uqc, quantity,
       taxable_value, igst, cgst, sgst, cess, null::char(15) as operator_gstin, null::text as marketplace,
       original_doc_number, original_doc_date, doc_value, business_id
from sales.v_filing_lines
union all
select source_kind, source_id, source_ref, gstin, return_instance_id, return_period, doc_date, doc_number,
       doc_kind, supply_class, counterparty_gstin, counterparty_name, pos_state_code, rate, hsn, uqc, quantity,
       taxable_value, igst, cgst, sgst, cess, operator_gstin, marketplace,
       original_doc_number, original_doc_date, doc_value, business_id
from imports.v_filing_lines;
