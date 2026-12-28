-- #910: a marketplace's own GSTR-1 summary (Amazon's Ready-to-File GSTR-1 workbook, Flipkart's GSTR Return Report), kept
-- as a check only and never as sales: its totals are compared with the sales read from the marketplace's reports, and it
-- carries the marketplace's own GSTIN, which the sales reports don't.
--
-- Insert-only, one row per upload, so every figure traces back to its file. The newest summary of a period is the one
-- compared. `period_start` is empty when neither the file's name nor its cells say which month it covers; then
-- `series_numbers` (the first and last number of each invoice series Flipkart lists) can still place it. `note_date` on a Meesho document number
-- (#907) is the date printed on a price-cut note's PDF. Forward-only and additive.

alter table imports.marketplace_doc_numbers add column note_date date;

create table imports.marketplace_summaries (
    id uuid primary key,
    business_id uuid not null,
    upload_id uuid not null,
    marketplace text not null check (marketplace in ('amazon', 'flipkart')),
    gstin char(15) not null,
    period_start date,
    period_end date,
    series_numbers text[] not null default '{}',
    operator_gstin char(15),
    taxable_value numeric(15, 2) not null,
    igst numeric(15, 2) not null,
    cgst numeric(15, 2) not null,
    sgst numeric(15, 2) not null,
    amended_rows int not null default 0 check (amended_rows >= 0),
    amended_periods text,
    created_at timestamptz not null default now(),
    unique (upload_id),
    check ((period_start is null) = (period_end is null) and (period_start is null or period_start <= period_end)),
    foreign key (upload_id, business_id) references imports.uploads (id, business_id)
);
create index marketplace_summaries_by_period on imports.marketplace_summaries (business_id, marketplace, period_end);

alter table imports.marketplace_summaries enable row level security;
alter table imports.marketplace_summaries force row level security;
create policy tenant_rw on imports.marketplace_summaries to app_rw
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '')
    with check (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy tenant_read_ro on imports.marketplace_summaries for select to app_ro
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy support_read on imports.marketplace_summaries for select to app_rw, app_ro
    using (platform.support_grant_active(business_id));
grant select, insert on imports.marketplace_summaries to app_rw;
grant select on imports.marketplace_summaries to app_ro;

grant select (business_id), delete on imports.marketplace_summaries to erasure_owner;
create policy erasure_select on imports.marketplace_summaries for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on imports.marketplace_summaries for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
