-- The bank account a business prints on its invoices for NEFT, RTGS and IMPS, beside the UPI QR (#990, D-233).
-- Additive only. One row per account; `position` is its place on the invoice. The app allows one account for now, and
-- more need no change here. Issued invoices keep their own copy in the print snapshot, so a row may be changed or deleted.

create table sales.bank_accounts (
    business_id uuid not null,
    position smallint not null check (position >= 1),
    account_name varchar(100) not null check (btrim(account_name) <> ''),
    account_number varchar(35) not null check (account_number ~ '^[A-Z0-9]{5,35}$'),
    ifsc varchar(11) not null check (ifsc ~ '^[A-Z]{4}0[A-Z0-9]{6}$'),
    bank_name varchar(100) not null check (btrim(bank_name) <> ''),
    branch varchar(100) check (branch is null or btrim(branch) <> ''),
    account_type text check (account_type is null or account_type in ('current', 'savings', 'cash_credit', 'overdraft')),
    version int not null default 1,
    updated_by uuid not null,
    updated_at timestamptz not null default now(),
    primary key (business_id, position)
);

alter table sales.bank_accounts enable row level security;
alter table sales.bank_accounts force row level security;
create policy tenant_rw on sales.bank_accounts to app_rw
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '')
    with check (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy tenant_read_ro on sales.bank_accounts for select to app_ro
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy support_read on sales.bank_accounts for select to app_rw, app_ro
    using (platform.support_grant_active(business_id));

grant select, insert, delete on sales.bank_accounts to app_rw;
grant update (account_name, account_number, ifsc, bank_name, branch, account_type, version, updated_by, updated_at)
    on sales.bank_accounts to app_rw;
grant select on sales.bank_accounts to app_ro;

-- Erasing a closed business (D-160) deletes it too; the step is in identity 202701011340.
grant select (business_id), delete on sales.bank_accounts to erasure_owner;
create policy erasure_select on sales.bank_accounts for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on sales.bank_accounts for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
