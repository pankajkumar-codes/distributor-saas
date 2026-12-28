-- filing.v_supply_lines carries a marketplace note's type (#906, #907, D-213). Additive: the same view with one column
-- appended; own documents have none.
create or replace view filing.v_supply_lines with (security_invoker = true) as
select source_kind, source_id, source_ref, gstin, return_instance_id, return_period, doc_date, doc_number,
       doc_kind, supply_class, counterparty_gstin, counterparty_name, pos_state_code, rate, hsn, uqc, quantity,
       taxable_value, igst, cgst, sgst, cess, null::char(15) as operator_gstin, null::text as marketplace,
       original_doc_number, original_doc_date, doc_value, business_id, null::text as note_type
from sales.v_filing_lines
union all
select source_kind, source_id, source_ref, gstin, return_instance_id, return_period, doc_date, doc_number,
       doc_kind, supply_class, counterparty_gstin, counterparty_name, pos_state_code, rate, hsn, uqc, quantity,
       taxable_value, igst, cgst, sgst, cess, operator_gstin, marketplace,
       original_doc_number, original_doc_date, doc_value, business_id, note_type
from imports.v_filing_lines;
