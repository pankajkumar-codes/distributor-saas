-- Marketplace payout files (#647, docs/PAYOUTS.md): a business uploads the payments report a marketplace gives it
-- (Meesho's "Payments to date" first), and Kartaa keeps every payout line as read. Behind the refdata switch
-- payouts.enabled (off by default). Forward-only and additive: new tables only.
--
-- - payout_files: one row per presigned POST, moving pending -> received -> read | rejected like gstr2b_files. A file
--   with the same checksum as one already read is turned away. Every upload is kept.
-- - payout_lines: each line the file holds, as read, with its row on the sheet so every figure traces back to the
--   file. Insert-only. Files can overlap (two downloads covering the same days): the month summary takes each
--   (marketplace, sub-order, transaction) from the latest read file that has it, so nothing is counted twice and a
--   later download's corrected amounts win, while the earlier file's lines stay as they were read.
-- - A payout line is never a sale, an invoice or revenue (CLAUDE.md rule 11). Nothing in GST filing reads these tables.

create table imports.payout_files (
    id uuid primary key,
    business_id uuid not null,
    s3_key text not null,
    file_name text not null check (file_name <> '' and length(file_name) <= 255),
    size_bytes bigint not null check (size_bytes > 0),
    marketplace text not null check (marketplace in ('meesho')),
    report text not null check (report in ('payments_to_date')),
    status text not null default 'pending' check (status in ('pending', 'received', 'read', 'rejected')),
    reject_reason text check (reject_reason is null or status = 'rejected'),
    checksum_sha256 char(64) check (checksum_sha256 ~ '^[0-9a-f]{64}$'),
    period_from date,
    period_to date,
    line_count int check (line_count >= 0),
    held_count int check (held_count >= 0),
    other_counts jsonb not null default '{}',
    created_by uuid not null,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    check (status <> 'read' or (checksum_sha256 is not null and line_count is not null and held_count is not null)),
    unique (id, business_id)
);
create index payout_files_by_business on imports.payout_files (business_id, created_at desc);
create unique index payout_files_one_per_checksum on imports.payout_files (business_id, checksum_sha256)
    where status = 'read';

create table imports.payout_lines (
    id uuid primary key,
    business_id uuid not null,
    file_id uuid not null,
    row_number int not null check (row_number > 0),
    marketplace text not null check (marketplace in ('meesho')),
    sub_order varchar(40),
    transaction_id varchar(120),
    payment_date date,
    order_date date,
    dispatch_date date,
    status varchar(120),
    price_type varchar(120),
    order_source varchar(120),
    sku varchar(120),
    catalog_id varchar(120),
    gst_percent numeric(9, 4),
    quantity numeric(18, 4),
    final_settlement numeric(18, 2),
    sale_amount numeric(18, 2),
    return_amount numeric(18, 2),
    fees numeric(18, 2),
    tcs numeric(18, 2),
    tds numeric(18, 2),
    compensation numeric(18, 2),
    claims numeric(18, 2),
    recovery numeric(18, 2),
    parts jsonb not null default '{}',
    reasons jsonb not null default '{}',
    hold text,
    check (hold is not null or (sub_order is not null and transaction_id is not null and payment_date is not null
                                and final_settlement is not null)),
    unique (file_id, row_number),
    foreign key (file_id, business_id) references imports.payout_files (id, business_id)
);
create index payout_lines_by_file on imports.payout_lines (business_id, file_id);
create index payout_lines_by_key on imports.payout_lines (business_id, marketplace, sub_order, transaction_id);
create index payout_lines_by_payment_date on imports.payout_lines (business_id, payment_date);

alter table imports.payout_files enable row level security;
alter table imports.payout_files force row level security;
create policy tenant_rw on imports.payout_files to app_rw
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '')
    with check (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy tenant_read_ro on imports.payout_files for select to app_ro
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy support_read on imports.payout_files for select to app_rw, app_ro
    using (platform.support_grant_active(business_id));
grant select, insert on imports.payout_files to app_rw;
grant select on imports.payout_files to app_ro;
grant update (status, reject_reason, checksum_sha256, period_from, period_to, line_count, held_count, other_counts,
              updated_at)
    on imports.payout_files to app_rw;

alter table imports.payout_lines enable row level security;
alter table imports.payout_lines force row level security;
create policy tenant_rw on imports.payout_lines to app_rw
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '')
    with check (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy tenant_read_ro on imports.payout_lines for select to app_ro
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy support_read on imports.payout_lines for select to app_rw, app_ro
    using (platform.support_grant_active(business_id));
grant select, insert on imports.payout_lines to app_rw;
grant select on imports.payout_lines to app_ro;

create trigger payout_lines_insert_only before update or delete on imports.payout_lines
    for each row execute function imports.refuse_change();
create trigger payout_lines_no_truncate before truncate on imports.payout_lines
    for each statement execute function imports.refuse_change();
