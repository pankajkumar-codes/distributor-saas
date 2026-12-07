-- The business's optional invoice logo (#613): a picture that prints at the top of the invoices, credit notes and debit
-- notes it issues. Forward-only and additive: one new table, built like business.signatures (#601, D-138).
--
-- Insert-only: an upload is a new row with the image, a removal a new row with none, and the latest row is the current
-- one (app_rw has SELECT and INSERT only). A finalized document names the row it printed in its print snapshot, so a
-- later change or removal never changes a document already issued. The image is PNG or JPEG, at most 200 KB, checked
-- by the app from its own bytes (picture.py); the checks here are the backstop.
create table business.logos (
    id uuid primary key,
    business_id uuid not null,
    content_type text check (content_type in ('image/png', 'image/jpeg')),
    image bytea check (octet_length(image) between 1 and 204800),
    width integer check (width between 1 and 2000),
    height integer check (height between 1 and 2000),
    sha256 text check (sha256 ~ '^[0-9a-f]{64}$'),
    created_by uuid not null,
    created_at timestamptz not null default now(),
    foreign key (business_id) references business.profiles (business_id),
    check ((image is null) = (content_type is null) and (image is null) = (width is null)
           and (image is null) = (height is null) and (image is null) = (sha256 is null))
);
create index logos_latest on business.logos (business_id, id desc);

alter table business.logos enable row level security;
alter table business.logos force row level security;
create policy tenant_rw on business.logos to app_rw
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '')
    with check (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy tenant_read_ro on business.logos for select to app_ro
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy support_read on business.logos for select to app_rw, app_ro
    using (platform.support_grant_active(business_id));

grant select, insert on business.logos to app_rw;
grant select on business.logos to app_ro;
