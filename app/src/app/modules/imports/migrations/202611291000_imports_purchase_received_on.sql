-- #550: when the goods or services on a confirmed purchase bill arrived (for goods in lots, the last lot). Input tax
-- credit is due only then (s.16(2)(b)), so the GSTR-3B worksheet counts the bill in that month. Null means on the bill
-- date, which is every bill confirmed before this. Additive: a nullable column and a check that holds for null.
alter table imports.purchase_reviews
    add column received_on date,
    add constraint purchase_reviews_received_after_bill check (received_on is null or received_on >= doc_date);

-- The published view gains the date, appended so existing readers keep their columns.
create or replace view imports.v_purchase_lines with (security_invoker = true) as
select r.business_id, r.id as review_id, r.supplier_gstin, r.supplier_name, r.doc_number, r.doc_date, r.fy,
       r.invoice_total, f.id as file_id, f.file_name, d.pages as source_pages, d.reader_id,
       l.id as line_id, l.line_no, l.draft_line_id, dl.page as source_page, dl.line_no as source_line_no,
       l.product_id, l.product_name, l.hsn, l.unit, l.quantity, l.taxable_value, l.gst_rate,
       l.igst, l.cgst, l.sgst, l.cess, r.purpose, r.reverse_charge, r.received_on
from imports.purchase_reviews r
join imports.purchase_review_lines l on l.review_id = r.id and l.business_id = r.business_id
join imports.purchase_drafts d on d.id = r.draft_id and d.business_id = r.business_id
join imports.purchase_files f on f.id = d.file_id and f.business_id = d.business_id
left join imports.purchase_draft_lines dl on dl.id = l.draft_line_id and dl.business_id = l.business_id
where r.decision = 'confirmed';
