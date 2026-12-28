-- #890: a supplier credit or debit note can be recorded without a bill in Kartaa. Amazon's fee credit notes carry no
-- original invoice number, and a note's bill may be from before the business used Kartaa. Such a note carries its own
-- section (purpose), reverse-charge tick and supplier name; a note on a bill keeps taking them from its bill, as before.
-- An uploaded credit-note file can be recorded as a note: draft_id says which draft it came from, and settles that draft.
-- Additive: review_id becomes nullable, new nullable columns, the view keeps its columns in order.
alter table imports.purchase_notes alter column review_id drop not null;
alter table imports.purchase_notes add column draft_id uuid;
alter table imports.purchase_notes add column purpose text check (purpose in ('resale', 'business_use'));
alter table imports.purchase_notes add column reverse_charge boolean;
alter table imports.purchase_notes add column supplier_name varchar(120);
alter table imports.purchase_notes add column original_number varchar(40);
alter table imports.purchase_notes add column original_date date;
alter table imports.purchase_notes add constraint purchase_notes_bill_or_own_section
    check (review_id is not null or (purpose is not null and reverse_charge is not null));
alter table imports.purchase_notes add constraint purchase_notes_draft_fkey
    foreign key (draft_id, business_id) references imports.purchase_drafts (id, business_id);
create unique index purchase_notes_one_per_draft on imports.purchase_notes (business_id, draft_id) where draft_id is not null;

-- The published view: each note with its bill's number, date, section and reverse-charge tick, or, for a note without a
-- bill in Kartaa, the original invoice it names (if any) and its own section and tick.
create or replace view imports.v_purchase_notes with (security_invoker = true) as
select n.business_id, n.id as note_id, n.review_id, n.kind, n.supplier_gstin, n.note_number, n.note_date, n.fy,
       n.taxable_value, n.igst, n.cgst, n.sgst, n.cess,
       cast(coalesce(r.doc_number, n.original_number) as varchar(40)) as doc_number,
       coalesce(r.doc_date, n.original_date) as doc_date,
       coalesce(r.purpose, n.purpose) as purpose,
       coalesce(r.reverse_charge, n.reverse_charge) as reverse_charge,
       cast(coalesce(r.supplier_name, n.supplier_name) as varchar(120)) as supplier_name
from imports.purchase_notes n
left join imports.purchase_reviews r on r.id = n.review_id and r.business_id = n.business_id
where n.review_id is null or r.decision = 'confirmed';
