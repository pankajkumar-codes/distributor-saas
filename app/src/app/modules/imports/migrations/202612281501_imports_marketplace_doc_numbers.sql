-- #903: Meesho's invoice and credit-note numbers, read from its Tax_invoice_details workbook (sheet Invoice_Info: Type,
-- Order Date, Suborder No., Product Description, HSN, Invoice No.). Meesho's sales report carries sub-order numbers only,
-- so this list is what ties each sale and return to the document number Meesho issued in the seller's name. Table 13
-- (documents issued) suggests Meesho's series from it; nothing else reads it, and it is never a sale (the sales stay in
-- the sales report), so nothing is counted twice.
--
-- Insert-only, one row per sheet row a file listed, with the upload and the row it came from, so every number traces back
-- to its file. The published view lists each (marketplace, kind, sub-order, number) once, so the same file uploaded again
-- changes nothing. Two different numbers for one sub-order and kind are both kept, and the reader of the list leaves that
-- sub-order out and names it rather than choosing.
-- CREDIT_DISCOUNT rows (a price-cut credit note in its own CM series, not tied to a return) are kept as their own kind.
-- Forward-only and additive: one new table and one published view.

create table imports.marketplace_doc_numbers (
    id uuid primary key,
    business_id uuid not null,
    upload_id uuid not null,
    row_number int not null check (row_number > 0),
    marketplace text not null check (marketplace in ('meesho')),
    doc_kind text not null check (doc_kind in ('invoice', 'credit_note', 'debit_note', 'credit_discount')),
    sub_order varchar(40) not null check (sub_order <> ''),
    doc_number varchar(16) not null check (doc_number ~ '^[A-Za-z0-9/-]{1,16}$'),
    order_date date,
    created_at timestamptz not null default now(),
    unique (upload_id, row_number),
    foreign key (upload_id, business_id) references imports.uploads (id, business_id)
);
create index marketplace_doc_numbers_by_sub_order on imports.marketplace_doc_numbers (business_id, marketplace, sub_order);
create index marketplace_doc_numbers_by_upload on imports.marketplace_doc_numbers (business_id, upload_id);

alter table imports.marketplace_doc_numbers enable row level security;
alter table imports.marketplace_doc_numbers force row level security;
create policy tenant_rw on imports.marketplace_doc_numbers to app_rw
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '')
    with check (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy tenant_read_ro on imports.marketplace_doc_numbers for select to app_ro
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy support_read on imports.marketplace_doc_numbers for select to app_rw, app_ro
    using (platform.support_grant_active(business_id));
grant select, insert on imports.marketplace_doc_numbers to app_rw;
grant select on imports.marketplace_doc_numbers to app_ro;
-- Erasing a closed business (#699, D-160): erasure_owner sees and deletes this business's rows only while
-- erasure.business names it, like every other imports table (202612151200_imports_erasure.sql).
grant select (business_id), delete on imports.marketplace_doc_numbers to erasure_owner;
create policy erasure_select on imports.marketplace_doc_numbers for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on imports.marketplace_doc_numbers for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

-- Published for filing (Table 13): only what a document number needs, from uploads that are still standing.
create view imports.v_marketplace_doc_numbers with (security_invoker = true) as
select distinct n.business_id, n.marketplace, n.doc_kind, n.sub_order, n.doc_number, n.order_date
from imports.marketplace_doc_numbers n
join imports.uploads u on u.id = n.upload_id and u.business_id = n.business_id
where u.status = 'parsed';
grant select on imports.v_marketplace_doc_numbers to app_rw, app_ro;
