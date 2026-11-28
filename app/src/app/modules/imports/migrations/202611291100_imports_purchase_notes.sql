-- #551: credit and debit notes a supplier issues against a purchase bill the business confirmed. The GST portal nets
-- B2B credit notes out of Table 4(A)(5) and adds debit notes (3B FAQ Q6; GST CA expert answer,
-- team/program-lead/ca-purchase-itc-3b-answer-v1.md section 5), so the GSTR-3B worksheet's purchase-bills tab does the
-- same, in the month of the note's date. A note never changes stock: a credit note may be a price cut with no goods
-- returned, and goods sent back are adjusted on the Stock page. Additive: one new insert-only table and one view.
--
-- - review_id: the confirmed bill the note is against (the same business, by the composite key). The note follows that
--   bill's section and reverse-charge tick in the worksheet.
-- - supplier_gstin, fy and note_key make the duplicate rule: one note per supplier, financial year, kind and number.
-- - The amounts are what the note says, never negative. The service refuses a credit note larger than what is left on
--   its bill; that needs the bill's lines, so it is checked there, under the bill's file lock.
create table imports.purchase_notes (
    id uuid primary key,
    business_id uuid not null,
    review_id uuid not null,
    kind text not null check (kind in ('credit', 'debit')),
    supplier_gstin char(15) not null,
    note_number varchar(40) not null,
    note_key varchar(40) not null,
    fy char(7) not null check (fy ~ '^[0-9]{4}-[0-9]{2}$'),
    note_date date not null,
    taxable_value numeric not null check (taxable_value >= 0),
    igst numeric not null default 0 check (igst >= 0),
    cgst numeric not null default 0 check (cgst >= 0),
    sgst numeric not null default 0 check (sgst >= 0),
    cess numeric not null default 0 check (cess >= 0),
    created_by uuid not null,
    created_at timestamptz not null default now(),
    check (taxable_value + igst + cgst + sgst + cess > 0),
    foreign key (review_id, business_id) references imports.purchase_reviews (id, business_id)
);
create unique index purchase_notes_one_number on imports.purchase_notes (business_id, supplier_gstin, fy, kind, note_key);
create index purchase_notes_review on imports.purchase_notes (business_id, review_id);

alter table imports.purchase_notes enable row level security;
alter table imports.purchase_notes force row level security;
create policy tenant_rw on imports.purchase_notes to app_rw
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '')
    with check (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy tenant_read_ro on imports.purchase_notes for select to app_ro
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy support_read on imports.purchase_notes for select to app_rw, app_ro
    using (platform.support_grant_active(business_id));
grant select, insert on imports.purchase_notes to app_rw;
grant select on imports.purchase_notes to app_ro;
create trigger purchase_notes_insert_only before update or delete on imports.purchase_notes
    for each row execute function imports.refuse_change();
create trigger purchase_notes_no_truncate before truncate on imports.purchase_notes
    for each statement execute function imports.refuse_change();

-- The published view: each note with its bill's number, date, section and reverse-charge tick.
create view imports.v_purchase_notes with (security_invoker = true) as
select n.business_id, n.id as note_id, n.review_id, n.kind, n.supplier_gstin, n.note_number, n.note_date, n.fy,
       n.taxable_value, n.igst, n.cgst, n.sgst, n.cess, r.doc_number, r.doc_date, r.purpose, r.reverse_charge,
       r.supplier_name
from imports.purchase_notes n
join imports.purchase_reviews r on r.id = n.review_id and r.business_id = n.business_id
where r.decision = 'confirmed';
grant select on imports.v_purchase_notes to app_rw, app_ro;
