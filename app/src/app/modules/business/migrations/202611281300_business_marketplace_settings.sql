-- Per-business settings for the marketplace reports (D-127 CEO decisions, issue #544, slice F1): what a report cannot say
-- and the seller enters once. First use: Flipkart's GSTIN for the seller's state (the e-commerce operator GSTIN, `etin`,
-- of Table 7 type E). Forward-only and additive: one new table.
--
-- Insert-only: a change is a new row and the latest row of a (marketplace, setting) wins, so what a return was built
-- on can be seen later (app_rw has SELECT and INSERT only). The value is a text; its meaning and checks are the
-- setting's (see marketplace_settings.py).
create table business.marketplace_settings (
    id uuid primary key,
    business_id uuid not null,
    marketplace text not null check (marketplace in ('amazon', 'flipkart', 'meesho')),
    setting text not null check (setting in ('operator_gstin', 'default_unit')),
    value text not null check (length(value) between 1 and 15),
    created_by uuid not null,
    created_at timestamptz not null default now(),
    foreign key (business_id) references business.profiles (business_id)
);
create index marketplace_settings_latest on business.marketplace_settings (business_id, marketplace, setting, created_at desc);

alter table business.marketplace_settings enable row level security;
alter table business.marketplace_settings force row level security;
create policy tenant_rw on business.marketplace_settings to app_rw
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '')
    with check (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy tenant_read_ro on business.marketplace_settings for select to app_ro
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy support_read on business.marketplace_settings for select to app_rw, app_ro
    using (platform.support_grant_active(business_id));

grant select, insert on business.marketplace_settings to app_rw;
grant select on business.marketplace_settings to app_ro;
