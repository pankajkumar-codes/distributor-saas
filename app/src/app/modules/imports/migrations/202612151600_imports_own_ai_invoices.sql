-- #732: the seller's own sales invoices made outside Kartaa (photos, scans, PDFs) read by AI. Each invoice the reader
-- finds is a draft the seller checks and confirms on a review screen; only a confirmed invoice is staged and confirmed
-- into imports.documents through the existing upload confirm. Forward-only and additive: new tables only.
--
-- - own_ai_files: one row per presigned POST, moving pending -> received -> read | rejected like purchase_files.
--   ai_read_at is set when the paid reader was asked (whatever it answered), so the monthly cap counts every call.
-- - own_ai_drafts: what the reader found for one invoice, exactly as read, as text (lines as a JSON array of text
--   fields). Insert-only. A file that was not read (switch off, cap reached, HEIC, failure) gets one blank draft
--   with `skip_reason`, so the seller can type it in against the stored file.
-- - own_ai_reviews: the seller's decision, once per draft: confirmed (with the run and upload its values were staged
--   and confirmed in) or set aside. Insert-only. The confirmed values themselves are the run's import_rows and the
--   imports.documents rows, which are insert-only already.

create table imports.own_ai_files (
    id uuid primary key,
    business_id uuid not null,
    s3_key text not null,
    file_name text not null check (file_name <> '' and length(file_name) <= 255),
    size_bytes bigint not null check (size_bytes > 0),
    kind text not null check (kind in ('pdf', 'image')),
    status text not null default 'pending' check (status in ('pending', 'received', 'read', 'rejected')),
    reject_reason text check (reject_reason is null or status = 'rejected'),
    checksum_sha256 char(64) check (checksum_sha256 ~ '^[0-9a-f]{64}$'),
    ai_read_at timestamptz,
    created_by uuid not null,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (id, business_id)
);
create index own_ai_files_by_business on imports.own_ai_files (business_id, created_at desc);
create unique index own_ai_files_one_per_checksum on imports.own_ai_files (business_id, checksum_sha256)
    where status = 'read';
create index own_ai_files_ai_read_at on imports.own_ai_files (business_id, ai_read_at) where ai_read_at is not null;

create table imports.own_ai_drafts (
    id uuid primary key,
    business_id uuid not null,
    file_id uuid not null,
    ordinal int not null check (ordinal > 0),
    reader_id text not null,
    skip_reason text,
    pages int[] not null,
    doc_type text,
    seller_gstin text,
    doc_number text,
    doc_date text,
    original_number text,
    buyer_gstin text,
    place_of_supply text,
    invoice_total text,
    unclear text[] not null default '{}',
    lines jsonb not null default '[]'::jsonb check (jsonb_typeof(lines) = 'array'),
    created_at timestamptz not null default now(),
    unique (id, business_id),
    unique (file_id, ordinal),
    foreign key (file_id, business_id) references imports.own_ai_files (id, business_id)
);
create index own_ai_drafts_by_file on imports.own_ai_drafts (business_id, file_id);

create table imports.own_ai_reviews (
    id uuid primary key,
    business_id uuid not null,
    draft_id uuid not null,
    decision text not null check (decision in ('confirmed', 'set_aside')),
    run_id uuid,
    upload_id uuid,
    doc_number varchar(40),
    doc_date date,
    created_by uuid not null,
    created_at timestamptz not null default now(),
    check (decision = 'set_aside' or (run_id is not null and upload_id is not null and doc_number is not null
                                      and doc_date is not null)),
    unique (id, business_id),
    unique (business_id, draft_id),
    foreign key (draft_id, business_id) references imports.own_ai_drafts (id, business_id),
    foreign key (run_id, business_id) references imports.import_runs (id, business_id),
    foreign key (upload_id, business_id) references imports.uploads (id, business_id)
);

alter table imports.own_ai_files enable row level security;
alter table imports.own_ai_files force row level security;
create policy tenant_rw on imports.own_ai_files to app_rw
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '')
    with check (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy tenant_read_ro on imports.own_ai_files for select to app_ro
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy support_read on imports.own_ai_files for select to app_rw, app_ro
    using (platform.support_grant_active(business_id));
grant select, insert on imports.own_ai_files to app_rw;
grant select on imports.own_ai_files to app_ro;
grant select (business_id), delete on imports.own_ai_files to erasure_owner;
create policy erasure_select on imports.own_ai_files for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on imports.own_ai_files for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

alter table imports.own_ai_drafts enable row level security;
alter table imports.own_ai_drafts force row level security;
create policy tenant_rw on imports.own_ai_drafts to app_rw
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '')
    with check (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy tenant_read_ro on imports.own_ai_drafts for select to app_ro
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy support_read on imports.own_ai_drafts for select to app_rw, app_ro
    using (platform.support_grant_active(business_id));
grant select, insert on imports.own_ai_drafts to app_rw;
grant select on imports.own_ai_drafts to app_ro;
grant select (business_id), delete on imports.own_ai_drafts to erasure_owner;
create policy erasure_select on imports.own_ai_drafts for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on imports.own_ai_drafts for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

alter table imports.own_ai_reviews enable row level security;
alter table imports.own_ai_reviews force row level security;
create policy tenant_rw on imports.own_ai_reviews to app_rw
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '')
    with check (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy tenant_read_ro on imports.own_ai_reviews for select to app_ro
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy support_read on imports.own_ai_reviews for select to app_rw, app_ro
    using (platform.support_grant_active(business_id));
grant select, insert on imports.own_ai_reviews to app_rw;
grant select on imports.own_ai_reviews to app_ro;
grant select (business_id), delete on imports.own_ai_reviews to erasure_owner;
create policy erasure_select on imports.own_ai_reviews for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on imports.own_ai_reviews for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant update (status, reject_reason, checksum_sha256, ai_read_at, updated_at) on imports.own_ai_files to app_rw;

create trigger own_ai_drafts_insert_only before update or delete on imports.own_ai_drafts
    for each row execute function imports.refuse_change();
create trigger own_ai_drafts_no_truncate before truncate on imports.own_ai_drafts
    for each statement execute function imports.refuse_change();
create trigger own_ai_reviews_insert_only before update or delete on imports.own_ai_reviews
    for each row execute function imports.refuse_change();
create trigger own_ai_reviews_no_truncate before truncate on imports.own_ai_reviews
    for each statement execute function imports.refuse_change();
