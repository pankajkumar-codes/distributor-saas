-- Closing a business, part 2 of issue #699 (docs/ACCOUNT_CLOSURE.md, D-157). Additive only.
--
-- - closure_requests: the owner's request to close, with the exit survey, the "call me" choice, and the date the
--   business's data is erased. While a request is open the business is `closing`: only its owners can sign in,
--   read only, to download and to undo. Undo, the 7-day reminder and the erasure fill in their own columns; nothing
--   else changes a row.
-- - retention_credits: a free month of GST filing given when an owner accepts the offer on the closing page. It is
--   stored as a credit because Kartaa is free for now (D-074); the payments milestone uses it. Insert-only.
-- - identity.auth_set_closing: the one definer that moves a business between `active` and `closing`. Only an active
--   owner of that business may call it (the T-013 rule: no app role updates identity.businesses).

create table identity.closure_requests (
    id uuid primary key,
    business_id uuid not null references identity.businesses (id),
    requested_by uuid not null,
    requested_at timestamptz not null default now(),
    erase_after timestamptz not null,
    reasons text[] not null check (cardinality(reasons) between 1 and 10),
    comment varchar(1000) check (comment is null or btrim(comment) <> ''),
    call_me boolean not null default false,
    phone varchar(20) check (phone is null or phone ~ '^\+?[0-9 ]{7,19}$'),
    undone_at timestamptz,
    undone_by uuid,
    reminded_at timestamptz,
    erased_at timestamptz,
    check ((undone_at is null) = (undone_by is null)),
    check (undone_at is null or erased_at is null)
);
-- At most one open request per business.
create unique index closure_requests_one_open on identity.closure_requests (business_id)
    where undone_at is null and erased_at is null;

create table identity.retention_credits (
    id uuid primary key,
    business_id uuid not null references identity.businesses (id),
    kind text not null check (kind in ('free_filing_month')),
    months int not null check (months between 1 and 12),
    reason text not null check (reason in ('closure_offer')),
    granted_by uuid not null,
    granted_at timestamptz not null default now()
);
create index retention_credits_business on identity.retention_credits (business_id, granted_at);

alter table identity.closure_requests enable row level security;
alter table identity.closure_requests force row level security;
create policy tenant_rw on identity.closure_requests to app_rw
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '')
    with check (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy tenant_read_ro on identity.closure_requests for select to app_ro
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');

alter table identity.retention_credits enable row level security;
alter table identity.retention_credits force row level security;
create policy tenant_rw on identity.retention_credits to app_rw
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '')
    with check (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy tenant_read_ro on identity.retention_credits for select to app_ro
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');

grant select, insert on identity.closure_requests, identity.retention_credits to app_rw;
grant update (undone_at, undone_by, reminded_at) on identity.closure_requests to app_rw;
grant select on identity.closure_requests, identity.retention_credits to app_ro;

-- identity_auth may change only the status of a business, and only through the function below.
grant update (status) on identity.businesses to identity_auth;
create policy biz_auth_close on identity.businesses for update to identity_auth using (true) with check (true);

create function identity.auth_set_closing(b uuid, closing boolean) returns boolean
language plpgsql security definer set search_path = pg_catalog, identity, pg_temp as $$
begin
    if not identity.caller_has_role(b, array['owner']) then
        raise exception 'only an owner can close or reopen a business' using errcode = 'IDO01';
    end if;
    update identity.businesses set status = case when closing then 'closing' else 'active' end
     where id = b and status = case when closing then 'active' else 'closing' end;
    return found;
end $$;
-- The RDS master may hand a function only to a role with CREATE on its schema; the
-- right is lent for this statement and taken back (as in 202610262040).
grant create on schema identity to identity_auth;
alter function identity.auth_set_closing(uuid, boolean) owner to identity_auth;
revoke create on schema identity from identity_auth;
revoke all on function identity.auth_set_closing(uuid, boolean) from public;
grant execute on function identity.auth_set_closing(uuid, boolean) to app_rw;
