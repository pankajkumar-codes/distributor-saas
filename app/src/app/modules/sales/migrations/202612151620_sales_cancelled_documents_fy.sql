-- A cancelled invoice's number can't be used again in the same financial year, so the AI reader of the seller's
-- outside sales invoices (#734, part of #732 / D-169) must find it as a duplicate. v_filing_lines leaves cancelled
-- documents out on purpose (they are not supplies), and v_cancelled_documents had no year to match on. This adds
-- fy as a new last column. The existing columns, rows and order stay the same, so filing's readers are unchanged.
create or replace view sales.v_cancelled_documents with (security_invoker = true) as
select d.business_id, d.gstin, d.return_instance_id, d.kind as doc_kind, d.doc_number, c.cancelled_at, d.fy
from sales.document_cancellations c
join sales.documents d on d.id = c.document_id and d.business_id = c.business_id
where not d.is_practice;
