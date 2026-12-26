-- Support requests raised inside Kartaa (issue #812, docs/SUPPORT_REQUESTS.md). Additive only.
--
-- - support_requests: one per problem a member of a business raises: a category from the app's list (its label is
--   kept as shown), a subject and a status (open, answered, closed). It belongs to the business: row-level
--   security keeps it to the bound business, and a support grant's read-only view does not show it.
-- - support_request_messages: the thread under a request, the customer's first message included. Insert-only.
-- - Staff (the internal team area) read and answer across businesses only through the definer functions below,
--   each guarded by identity.auth_support_caller(): a support account with two-step sign-in on.
-- - erasure_owner may delete both while erasing a closed business (202612261010 adds them to the function).

create table identity.support_requests (
    id uuid primary key,
    business_id uuid not null references identity.businesses (id),
    created_by uuid not null,
    category varchar(40) not null check (category ~ '^[a-z][a-z_]{1,39}$'),
    category_label varchar(80) not null check (btrim(category_label) <> ''),
    subject varchar(150) not null check (btrim(subject) <> ''),
    status text not null default 'open' check (status in ('open', 'answered', 'closed')),
    created_at timestamptz not null default now(),
    last_message_at timestamptz not null default now(),
    last_author text not null default 'customer' check (last_author in ('customer', 'staff')),
    closed_at timestamptz,
    check ((status = 'closed') = (closed_at is not null))
);
create index support_requests_business on identity.support_requests (business_id, last_message_at desc);
create index support_requests_inbox on identity.support_requests (status, last_message_at desc);

create table identity.support_request_messages (
    id uuid primary key,
    request_id uuid not null references identity.support_requests (id),
    business_id uuid not null references identity.businesses (id),
    author text not null check (author in ('customer', 'staff')),
    author_user_id uuid not null,
    body varchar(4000) not null check (btrim(body) <> ''),
    created_at timestamptz not null default now()
);
create index support_request_messages_request on identity.support_request_messages (request_id, created_at);

alter table identity.support_requests enable row level security;
alter table identity.support_requests force row level security;
create policy tenant_rw on identity.support_requests to app_rw
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '')
    with check (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy tenant_read_ro on identity.support_requests for select to app_ro
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');

alter table identity.support_request_messages enable row level security;
alter table identity.support_request_messages force row level security;
-- A customer writes only their own customer messages; team replies go through support_reply_as_staff below.
create policy tenant_rw on identity.support_request_messages to app_rw
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '')
    with check (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = ''
               and author = 'customer'
               and author_user_id = nullif(current_setting('app.user_id', true), '')::uuid);
create policy tenant_read_ro on identity.support_request_messages for select to app_ro
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');

grant select, insert on identity.support_requests, identity.support_request_messages to app_rw;
grant update (status, last_message_at, last_author, closed_at) on identity.support_requests to app_rw;
grant select on identity.support_requests, identity.support_request_messages to app_ro;

-- The staff functions run as identity_auth; each checks the caller first.
grant select, update (status, last_message_at, last_author, closed_at) on identity.support_requests to identity_auth;
grant select, insert on identity.support_request_messages to identity_auth;
create policy staff_auth on identity.support_requests to identity_auth using (true) with check (true);
create policy staff_auth on identity.support_request_messages to identity_auth using (true) with check (true);

-- Erasing a closed business (D-160): the same column, DELETE and policies as the other identity tables.
grant select (business_id), delete on identity.support_requests to erasure_owner;
create policy erasure_select on identity.support_requests for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on identity.support_requests for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
grant select (business_id), delete on identity.support_request_messages to erasure_owner;
create policy erasure_select on identity.support_request_messages for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on identity.support_request_messages for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant create on schema identity to identity_auth;
set role identity_auth;

-- The inbox: newest activity first, optionally one status, paged by (last_message_at, id).
create function identity.support_inbox(p_status text, p_before_at timestamptz, p_before_id uuid, p_limit int)
returns table (id uuid, business_id uuid, business_name text, category text, category_label text, subject text,
               status text, created_at timestamptz, last_message_at timestamptz, last_author text)
language sql stable security definer set search_path = pg_catalog, identity, pg_temp as $$
    select r.id, r.business_id, coalesce(b.name, 'A business')::text, r.category::text, r.category_label::text,
           r.subject::text, r.status, r.created_at, r.last_message_at, r.last_author
    from identity.support_requests r
    join identity.businesses b on b.id = r.business_id
    where identity.auth_support_caller() is not null
      and (p_status is null or r.status = p_status)
      and (p_before_at is null or (r.last_message_at, r.id) < (p_before_at, p_before_id))
    order by r.last_message_at desc, r.id desc
    limit least(greatest(coalesce(p_limit, 50), 1), 200)
$$;

-- One request, with who raised it (their email, so staff can write back) and the business.
create function identity.support_request_for_staff(p_id uuid)
returns table (id uuid, business_id uuid, business_name text, requester_email text, category text,
               category_label text, subject text, status text, created_at timestamptz, last_message_at timestamptz,
               last_author text, closed_at timestamptz)
language sql stable security definer set search_path = pg_catalog, identity, pg_temp as $$
    select r.id, r.business_id, coalesce(b.name, 'A business')::text, u.email::text,
           r.category::text, r.category_label::text, r.subject::text, r.status, r.created_at, r.last_message_at,
           r.last_author, r.closed_at
    from identity.support_requests r
    join identity.businesses b on b.id = r.business_id
    left join identity.users u on u.id = r.created_by
    where identity.auth_support_caller() is not null and r.id = p_id
$$;

create function identity.support_messages_for_staff(p_id uuid)
returns table (id uuid, author text, body text, created_at timestamptz)
language sql stable security definer set search_path = pg_catalog, identity, pg_temp as $$
    select m.id, m.author, m.body::text, m.created_at
    from identity.support_request_messages m
    where identity.auth_support_caller() is not null and m.request_id = p_id
    order by m.created_at, m.id
$$;

-- A staff reply: the message, and the request becomes answered (a reply to a closed request reopens it as answered).
-- Returns null when the caller is not support or the request does not exist; 'added' for a new message; 'repeat' when
-- p_message_id is already this request's message (a retry: nothing changes and no email goes again); 'taken' when that
-- id belongs to another request.
create function identity.support_reply_as_staff(p_id uuid, p_message_id uuid, p_body text) returns text
language plpgsql volatile security definer set search_path = pg_catalog, identity, pg_temp as $$
declare
    me uuid := identity.auth_support_caller();
    b uuid;
    other uuid;
begin
    if me is null then
        return null;
    end if;
    select r.business_id into b from identity.support_requests r where r.id = p_id for update;
    if b is null then
        return null;
    end if;
    select m.request_id into other from identity.support_request_messages m where m.id = p_message_id;
    if other is not null then
        return case when other = p_id then 'repeat' else 'taken' end;
    end if;
    insert into identity.support_request_messages (id, request_id, business_id, author, author_user_id, body)
    values (p_message_id, p_id, b, 'staff', me, p_body);
    update identity.support_requests
       set status = 'answered', closed_at = null, last_message_at = now(), last_author = 'staff'
     where id = p_id;
    return 'added';
end $$;

-- Staff set a status (open, answered, closed). False when not support or no such request.
create function identity.support_set_status_as_staff(p_id uuid, p_status text) returns boolean
language plpgsql volatile security definer set search_path = pg_catalog, identity, pg_temp as $$
begin
    if identity.auth_support_caller() is null or p_status not in ('open', 'answered', 'closed') then
        return false;
    end if;
    update identity.support_requests
       set status = p_status, closed_at = case when p_status = 'closed' then coalesce(closed_at, now()) end
     where id = p_id;
    return found;
end $$;

reset role;
revoke create on schema identity from identity_auth;

revoke all on function identity.support_inbox(text, timestamptz, uuid, int) from public;
revoke all on function identity.support_request_for_staff(uuid) from public;
revoke all on function identity.support_messages_for_staff(uuid) from public;
revoke all on function identity.support_reply_as_staff(uuid, uuid, text) from public;
revoke all on function identity.support_set_status_as_staff(uuid, text) from public;
grant execute on function identity.support_inbox(text, timestamptz, uuid, int) to app_rw;
grant execute on function identity.support_request_for_staff(uuid) to app_rw;
grant execute on function identity.support_messages_for_staff(uuid) to app_rw;
grant execute on function identity.support_reply_as_staff(uuid, uuid, text) to app_rw;
grant execute on function identity.support_set_status_as_staff(uuid, text) to app_rw;
-- The staff routes' one guard (support_requests.require_staff) asks the same question the functions above ask.
grant execute on function identity.auth_support_caller() to app_rw;
