-- Payments received against issued invoices, and the UPI details printed on them (#599, docs/PAYMENTS.md, D-137).
-- Additive only. Everything is read and written only while refdata `payments.enabled` is true.
--
-- - payments and payment_removals are insert-only (the documents' pattern): a payment is never edited or deleted;
--   removing one writes a removal row with the reason beside it, so the record and the audit trail stay whole.
-- - A payment is a business record beside the invoice. It is not a ledger posting, it never changes the invoice row
--   and nothing in GST filing reads it (CLAUDE.md rules 9 and 11).
-- - Money is numeric(18, 2); the service refuses more than the balance due under the invoice's advisory lock.
-- - payment_settings holds one row per business: the UPI ID and payee name finalize copies onto new invoices.

create table sales.payments (
    id uuid primary key,
    business_id uuid not null,
    document_id uuid not null,  -- an issued invoice (the service refuses notes)
    amount numeric(18, 2) not null check (amount > 0),
    received_on date not null,
    mode text not null check (mode in ('cash', 'upi', 'bank_transfer', 'cheque', 'card', 'other')),
    reference varchar(60) check (reference is null or btrim(reference) <> ''),
    note varchar(300) check (note is null or btrim(note) <> ''),
    recorded_by uuid not null,
    recorded_at timestamptz not null default now(),
    unique (id, business_id),
    foreign key (document_id, business_id) references sales.documents (id, business_id)
);
create index payments_document on sales.payments (business_id, document_id);

create table sales.payment_removals (
    payment_id uuid primary key,
    business_id uuid not null,
    reason varchar(300) not null check (btrim(reason) <> ''),
    removed_by uuid not null,
    removed_at timestamptz not null default now(),
    foreign key (payment_id, business_id) references sales.payments (id, business_id)
);

create trigger payments_insert_only before update or delete on sales.payments
    for each row execute function sales.refuse_change();
create trigger payments_no_truncate before truncate on sales.payments
    for each statement execute function sales.refuse_change();
create trigger payment_removals_insert_only before update or delete on sales.payment_removals
    for each row execute function sales.refuse_change();
create trigger payment_removals_no_truncate before truncate on sales.payment_removals
    for each statement execute function sales.refuse_change();

create table sales.payment_settings (
    business_id uuid primary key,
    upi_id varchar(256) check (upi_id is null or upi_id ~ '^[A-Za-z0-9._-]{2,}@[A-Za-z][A-Za-z0-9]{1,63}$'),
    upi_name varchar(100) check (upi_name is null or btrim(upi_name) <> ''),
    version int not null default 1,
    updated_by uuid not null,
    updated_at timestamptz not null default now()
);

alter table sales.payments enable row level security;
alter table sales.payments force row level security;
create policy tenant_rw on sales.payments to app_rw
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '')
    with check (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy tenant_read_ro on sales.payments for select to app_ro
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy support_read on sales.payments for select to app_rw, app_ro
    using (platform.support_grant_active(business_id));

alter table sales.payment_removals enable row level security;
alter table sales.payment_removals force row level security;
create policy tenant_rw on sales.payment_removals to app_rw
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '')
    with check (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy tenant_read_ro on sales.payment_removals for select to app_ro
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy support_read on sales.payment_removals for select to app_rw, app_ro
    using (platform.support_grant_active(business_id));

alter table sales.payment_settings enable row level security;
alter table sales.payment_settings force row level security;
create policy tenant_rw on sales.payment_settings to app_rw
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '')
    with check (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy tenant_read_ro on sales.payment_settings for select to app_ro
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy support_read on sales.payment_settings for select to app_rw, app_ro
    using (platform.support_grant_active(business_id));

grant select, insert on sales.payments, sales.payment_removals to app_rw;
grant select, insert, update (upi_id, upi_name, version, updated_by, updated_at) on sales.payment_settings to app_rw;
grant select on sales.payments, sales.payment_removals, sales.payment_settings to app_ro;
