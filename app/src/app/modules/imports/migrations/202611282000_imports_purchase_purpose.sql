-- #546, D-125: Purchase invoices has two sections. "resale" (goods the business will sell: each line is received into a
-- new or existing product, with a stock-in movement, as before) and "business_use" (setup and business use: laptops,
-- furniture, rent, professional fees; recorded for the purchase register and the GSTR-3B worksheet only, with no product
-- and no stock). Forward-only and additive: every existing file, review and line is "resale", which is what it was, and
-- no existing row changes. The tables stay insert-only (their triggers and grants cover the new columns).
--
-- - purchase_files.purpose: the section the file was uploaded under, so each tab lists its own bills to check.
-- - purchase_reviews.purpose: the section the business confirmed the bill under (it may move a bill on the check screen).
-- - purchase_reviews.reverse_charge: the business ticked "Reverse charge" (the buyer pays the tax). Such bills are kept
--   out of the GSTR-3B 4(A)(5) total (CA answer, team/program-lead/ca-purchase-itc-3b-answer-v1.md section 1).
-- - purchase_review_lines.purpose: the review's purpose, copied so the line's own shape can be checked here:
--   a resale line has a product, an HSN and a quantity; a business-use line has no product, and HSN (or SAC) and
--   quantity are optional (a service has no quantity).
alter table imports.purchase_files
    add column purpose text not null default 'resale' check (purpose in ('resale', 'business_use'));

alter table imports.purchase_reviews
    add column purpose text not null default 'resale' check (purpose in ('resale', 'business_use')),
    add column reverse_charge boolean not null default false;

alter table imports.purchase_review_lines
    alter column product_id drop not null,
    alter column hsn drop not null,
    alter column quantity drop not null,
    add column purpose text not null default 'resale' check (purpose in ('resale', 'business_use')),
    add constraint purchase_review_lines_purpose_shape check (
        (purpose = 'resale' and product_id is not null and hsn is not null and quantity is not null)
        or (purpose = 'business_use' and product_id is null and not created_product));

-- The published view gains the section and the reverse-charge tick, appended so existing readers keep their columns.
create or replace view imports.v_purchase_lines with (security_invoker = true) as
select r.business_id, r.id as review_id, r.supplier_gstin, r.supplier_name, r.doc_number, r.doc_date, r.fy,
       r.invoice_total, f.id as file_id, f.file_name, d.pages as source_pages, d.reader_id,
       l.id as line_id, l.line_no, l.draft_line_id, dl.page as source_page, dl.line_no as source_line_no,
       l.product_id, l.product_name, l.hsn, l.unit, l.quantity, l.taxable_value, l.gst_rate,
       l.igst, l.cgst, l.sgst, l.cess, r.purpose, r.reverse_charge
from imports.purchase_reviews r
join imports.purchase_review_lines l on l.review_id = r.id and l.business_id = r.business_id
join imports.purchase_drafts d on d.id = r.draft_id and d.business_id = r.business_id
join imports.purchase_files f on f.id = d.file_id and f.business_id = d.business_id
left join imports.purchase_draft_lines dl on dl.id = l.draft_line_id and dl.business_id = l.business_id
where r.decision = 'confirmed';
