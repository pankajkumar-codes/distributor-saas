-- What a marketplace note is, where its name or its number alone does not say (#906, #907, D-213). Flipkart's bank-offer
-- cash back: the paper Flipkart calls a credit note raises the sale's value and the one it calls a debit note lowers it, so
-- doc_kind holds the effect and note_type the printed name (GSTR-1 Table 13). Meesho's price cut: a credit note with no
-- goods. Forward-only and additive: one nullable column, no backfill, and one column appended to the view.
alter table imports.documents add column note_type text
    check (note_type is null or note_type in ('bank_offer_credit_note', 'bank_offer_debit_note', 'price_cut'));

create or replace view imports.v_filing_lines with (security_invoker = true) as
select d.business_id, d.id as source_id, d.id as document_id,
       case when d.source = 'marketplace' then 'marketplace_row'
            when d.doc_kind = 'invoice' then 'own_invoice' when d.doc_kind = 'debit_note' then 'own_debit_note'
            else 'own_credit_note' end as source_kind,
       d.doc_kind, r.filename || ' row ' || ir.row_number as source_ref, d.doc_number, d.doc_date, d.gstin, d.fy,
       coalesce(d.doc_total, t.lines_total) as doc_value,
       d.original_doc_number, d.original_doc_date, d.original_not_in_app,
       d.return_instance_id, d.return_period, d.supply_class,
       d.counterparty_gstin, null::text as counterparty_name, d.pos_state_code, d.is_inter_state,
       l.id as line_id, l.line_pos as line_no, l.hsn,
       coalesce(nullif(upper(btrim(l.unit)), ''), 'NA') as uqc,
       coalesce(l.quantity, 0) as quantity, l.rate, l.taxable_value, l.igst, l.cgst, l.sgst, l.cess,
       d.operator_gstin, d.marketplace,
       case when d.source = 'marketplace' then nullif(btrim(ir.normalized ->> 'sku'), '') end as sku,
       d.note_type
from imports.documents d
join imports.document_lines l on l.document_id = d.id and l.business_id = d.business_id
join imports.import_rows ir on ir.id = l.source_row_id and ir.business_id = l.business_id
join imports.import_runs r on r.id = ir.run_id and r.business_id = ir.business_id
cross join lateral (
    select sum(x.taxable_value + x.igst + x.cgst + x.sgst + x.cess) as lines_total
    from imports.document_lines x
    where x.document_id = d.id and x.business_id = d.business_id
      and not exists (select 1 from imports.document_lines s where s.supersedes = x.id)
) t
where d.source in ('own_upload', 'marketplace')
  and (d.doc_kind in ('invoice', 'credit_note') or (d.doc_kind = 'debit_note' and d.supply_class is not null))
  and not exists (select 1 from imports.document_lines s where s.supersedes = l.id);
