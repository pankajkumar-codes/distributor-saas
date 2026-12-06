-- GSTR-2B matching (#597, D-134): a business uploads the GSTR-2B JSON it downloaded from the GST portal, and the
-- screen compares its supplier records with the purchase bills the business confirmed. Behind the refdata switch
-- purchases.gstr2b.enabled (off by default). Forward-only and additive: new tables only.
--
-- - gstr2b_files: one row per presigned POST, moving pending -> received -> read | rejected like purchase_files.
--   Once read it carries the return period and the GSTR-2B's own generation date. A file with the same checksum as
--   one already read is turned away. Every upload is kept; the latest read file for a period is the one matched.
-- - gstr2b_records: each B2B invoice, B2B note and amendment the file holds, as read, with its position in the file
--   so every figure traces back to the file. Insert-only. Matching is computed when the screen asks, never stored, so
--   a bill confirmed later is matched without rewriting anything.

create table imports.gstr2b_files (
    id uuid primary key,
    business_id uuid not null,
    s3_key text not null,
    file_name text not null check (file_name <> '' and length(file_name) <= 255),
    size_bytes bigint not null check (size_bytes > 0),
    status text not null default 'pending' check (status in ('pending', 'received', 'read', 'rejected')),
    reject_reason text check (reject_reason is null or status = 'rejected'),
    checksum_sha256 char(64) check (checksum_sha256 ~ '^[0-9a-f]{64}$'),
    period char(7) check (period ~ '^[0-9]{4}-[0-9]{2}$'),
    generated_on date,
    record_count int check (record_count >= 0),
    other_counts jsonb not null default '{}',
    created_by uuid not null,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    check (status <> 'read' or (period is not null and checksum_sha256 is not null and record_count is not null)),
    unique (id, business_id)
);
create index gstr2b_files_by_business on imports.gstr2b_files (business_id, created_at desc);
create index gstr2b_files_by_period on imports.gstr2b_files (business_id, period, created_at desc) where status = 'read';
create unique index gstr2b_files_one_per_checksum on imports.gstr2b_files (business_id, checksum_sha256)
    where status = 'read';

create table imports.gstr2b_records (
    id uuid primary key,
    business_id uuid not null,
    file_id uuid not null,
    position int not null check (position > 0),
    section text not null check (section in ('b2b', 'b2ba', 'cdnr', 'cdnra')),
    doc_type text not null check (doc_type in ('invoice', 'credit', 'debit')),
    supplier_gstin char(15) not null,
    supplier_name varchar(200),
    doc_number varchar(40) not null check (doc_number <> ''),
    doc_key varchar(40) not null,
    original_number varchar(40),
    doc_date date not null,
    fy char(7) not null check (fy ~ '^[0-9]{4}-[0-9]{2}$'),
    doc_value numeric,
    place_of_supply char(2),
    reverse_charge boolean not null,
    itc_available boolean not null,
    itc_reason text,
    taxable_value numeric not null,
    igst numeric not null default 0,
    cgst numeric not null default 0,
    sgst numeric not null default 0,
    cess numeric not null default 0,
    supplier_period char(7),
    supplier_filed_on date,
    unique (file_id, position),
    foreign key (file_id, business_id) references imports.gstr2b_files (id, business_id)
);
create index gstr2b_records_by_file on imports.gstr2b_records (business_id, file_id);
create index gstr2b_records_by_key on imports.gstr2b_records (business_id, supplier_gstin, fy, doc_key);

alter table imports.gstr2b_files enable row level security;
alter table imports.gstr2b_files force row level security;
create policy tenant_rw on imports.gstr2b_files to app_rw
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '')
    with check (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy tenant_read_ro on imports.gstr2b_files for select to app_ro
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy support_read on imports.gstr2b_files for select to app_rw, app_ro
    using (platform.support_grant_active(business_id));
grant select, insert on imports.gstr2b_files to app_rw;
grant select on imports.gstr2b_files to app_ro;
grant update (status, reject_reason, checksum_sha256, period, generated_on, record_count, other_counts, updated_at)
    on imports.gstr2b_files to app_rw;

alter table imports.gstr2b_records enable row level security;
alter table imports.gstr2b_records force row level security;
create policy tenant_rw on imports.gstr2b_records to app_rw
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '')
    with check (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy tenant_read_ro on imports.gstr2b_records for select to app_ro
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy support_read on imports.gstr2b_records for select to app_rw, app_ro
    using (platform.support_grant_active(business_id));
grant select, insert on imports.gstr2b_records to app_rw;
grant select on imports.gstr2b_records to app_ro;

create trigger gstr2b_records_insert_only before update or delete on imports.gstr2b_records
    for each row execute function imports.refuse_change();
create trigger gstr2b_records_no_truncate before truncate on imports.gstr2b_records
    for each statement execute function imports.refuse_change();
