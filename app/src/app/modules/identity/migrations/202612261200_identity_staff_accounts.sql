-- Company accounts with roles (D-187): the people who run Kartaa, not its customers.
--
-- users.staff_role is null for every customer. A company account has one role:
--   owner      support, customer numbers, customer emails, the team
--   support    support only
--   marketing  customer numbers and emails
--   product    customer numbers only
-- users.is_support stays and always follows the role (owner and support), so everything that already asks "may this
-- person use a support grant?" keeps its meaning. A trigger keeps the two in step whichever one is written.
--
-- Every check goes through identity.auth_staff_may(area), which is true only for the bound caller (app.user_sub and
-- app.user_id, set by the unit of work after the session is checked), with two-step sign-in on. It never takes a user
-- ID as an argument.
--
-- A company account is made only from a row in staff_invites: the first by the one-time command (migrator/staff.py),
-- later ones by the owner. It never is, and never becomes, a member of a business (AC2-14, now for every role).

alter table identity.users add column staff_role text
    check (staff_role in ('owner', 'support', 'marketing', 'product'));

create table identity.staff_invites (
    id uuid primary key,
    email text not null check (email = lower(btrim(email)) and position('@' in email) > 1),
    role text not null check (role in ('owner', 'support', 'marketing', 'product')),
    created_at timestamptz not null default now(),
    created_by uuid references identity.users (id),   -- null: the one-time command
    expires_at timestamptz not null,
    accepted_at timestamptz,
    accepted_by uuid references identity.users (id),
    revoked_at timestamptz,
    check ((accepted_at is null) = (accepted_by is null)),
    check (expires_at > created_at)
);
create unique index staff_invites_one_open on identity.staff_invites (email)
    where accepted_at is null and revoked_at is null;
alter table identity.staff_invites enable row level security;
alter table identity.staff_invites force row level security;
-- Only the definer functions below; app_rw and app_ro hold no right on the table.
create policy staff_invites_auth on identity.staff_invites to identity_auth using (true) with check (true);
grant select, insert, update on identity.staff_invites to identity_auth;

-- is_support follows staff_role. Written the old way (is_support alone, as local scripts do), the role follows it.
create function identity.sync_staff_role() returns trigger
language plpgsql set search_path = pg_catalog, pg_temp as $$
begin
    if tg_op = 'INSERT' then
        if new.staff_role is null and new.is_support then
            new.staff_role := 'support';
        end if;
    elsif new.staff_role is not distinct from old.staff_role and new.is_support <> old.is_support then
        new.staff_role := case when new.is_support then 'support' end;
    end if;
    new.is_support := coalesce(new.staff_role in ('owner', 'support'), false);
    return new;
end $$;
revoke all on function identity.sync_staff_role() from public;
create trigger users_sync_staff_role before insert or update on identity.users
    for each row execute function identity.sync_staff_role();
-- The row security on users is forced for its owner too, so any support account made before this one is reached as
-- identity_auth, whose policy covers every row.
set role identity_auth;
update identity.users set staff_role = 'support' where is_support and staff_role is null;
reset role;

grant create on schema identity to identity_auth;
set role identity_auth;

-- Whether this provider user is a company account. Sign-in, its confirmation and refresh ask it, so a company account
-- works only on the team address and a customer's only on the site.
create function identity.auth_staff_account(p_sub text) returns boolean
language sql stable security definer set search_path = pg_catalog, identity, pg_temp as $$
    select exists (select 1 from identity.users where cognito_sub = p_sub and staff_role is not null)
$$;

-- The bound caller's role, or null: a customer, or a company account that hasn't turned on two-step sign-in.
create function identity.auth_staff_role() returns text
language sql stable security definer set search_path = pg_catalog, identity, pg_temp as $$
    select staff_role from identity.users
    where cognito_sub = nullif(current_setting('app.user_sub', true), '')
      and id = nullif(current_setting('app.user_id', true), '')::uuid
      and totp_enabled_at is not null
$$;

create function identity.auth_staff_may(p_area text) returns boolean
language sql stable security definer set search_path = pg_catalog, identity, pg_temp as $$
    select coalesce(case p_area
        when 'support' then identity.auth_staff_role() in ('owner', 'support')
        when 'numbers' then identity.auth_staff_role() in ('owner', 'marketing', 'product')
        when 'emails'  then identity.auth_staff_role() in ('owner', 'marketing')
        when 'team'    then identity.auth_staff_role() = 'owner'
    end, false)
$$;

-- An open invitation for this email. Sign-up asks it, before and after the code.
create function identity.auth_staff_invited(p_email text) returns boolean
language sql stable security definer set search_path = pg_catalog, identity, pg_temp as $$
    select exists (select 1 from identity.staff_invites
                   where email = lower(btrim(p_email)) and accepted_at is null and revoked_at is null
                     and expires_at > now())
$$;

-- Makes the user sign-up has just created a company account, from the open invitation for its own email. The role, or
-- null if there is no open invitation; the caller then rolls the whole sign-up back.
create function identity.auth_staff_join(p_user_id uuid) returns text
language plpgsql volatile security definer set search_path = pg_catalog, identity, pg_temp as $$
declare
    inv identity.staff_invites%rowtype;
begin
    select i.* into inv
    from identity.staff_invites i join identity.users u on u.email = i.email
    where u.id = p_user_id and u.staff_role is null
      and i.accepted_at is null and i.revoked_at is null and i.expires_at > now()
    for update of i;
    if not found then
        return null;
    end if;
    update identity.users set staff_role = inv.role where id = p_user_id;
    update identity.staff_invites set accepted_at = now(), accepted_by = p_user_id where id = inv.id;
    return inv.role;
end $$;

-- Raises if this email can't be given a company account: IDS03 when it has a customer login, or an open invitation to
-- join a customer's business (accepting it would make one); IDS04 when it is on the team already. "Customer" is any
-- login that isn't a company account, whether or not it owns a business.
create function identity.staff_check_email(p_email text) returns void
language plpgsql stable security definer set search_path = pg_catalog, identity, pg_temp as $$
begin
    if exists (select 1 from identity.users where email = p_email and staff_role is null)
       or exists (select 1 from identity.invitations
                  where email = p_email and status = 'pending' and expires_at > now()) then
        raise exception 'this email is already used by a customer; use a different one' using errcode = 'IDS03';
    end if;
    if exists (select 1 from identity.users where email = p_email) then
        raise exception 'this email is already on the team' using errcode = 'IDS04';
    end if;
end $$;

-- Whether an email belongs to the company: an account, or an open invitation. Sign-up on the site and a customer's own
-- team invitations ask it, so a company email never becomes a customer.
create function identity.auth_staff_email(p_email text) returns boolean
language sql stable security definer set search_path = pg_catalog, identity, pg_temp as $$
    select identity.auth_staff_invited(p_email)
        or exists (select 1 from identity.users where email = lower(btrim(p_email)) and staff_role is not null)
$$;

-- The one-time command (migrator/staff.py). No application role may run it: only the migrator, as identity_auth. It
-- adds the first owner and nothing else, so it stops working once an owner exists.
create function identity.staff_invite_first_owner(p_id uuid, p_email text, p_days int)
returns timestamptz
language plpgsql volatile security definer set search_path = pg_catalog, identity, pg_temp as $$
declare
    e text := lower(btrim(p_email));
    until timestamptz := now() + make_interval(days => p_days);
begin
    perform pg_advisory_xact_lock(hashtextextended('staff_first_owner', 0));
    if exists (select 1 from identity.users where staff_role = 'owner' and cognito_sub not like 'deleted:%') then
        raise exception 'an owner account already exists' using errcode = 'IDS02';
    end if;
    perform identity.staff_check_email(e);
    -- Run again (a typing mistake, or the time ran out): the earlier invitation stops working.
    update identity.staff_invites set revoked_at = now()
    where (role = 'owner' or email = e) and accepted_at is null and revoked_at is null;
    insert into identity.staff_invites (id, email, role, expires_at) values (p_id, e, 'owner', until);
    return until;
end $$;

-- Support's list with who gave access, when and why (auth_support_grants keeps its shape for the code that is live
-- while this migration runs).
create function identity.auth_support_open_grants()
returns table (grant_id uuid, business_id uuid, business_name text, starts_at timestamptz, expires_at timestamptz,
               reason text, given_by text)
language sql stable security definer set search_path = pg_catalog, identity, pg_temp as $$
    select g.id, g.business_id, coalesce(g.business_name, b.name)::text, g.starts_at, g.expires_at, g.reason::text,
           coalesce(nullif(btrim(u.name), ''), u.email)::text
    from identity.support_grants g
    join identity.businesses b on b.id = g.business_id
    left join identity.users u on u.id = g.granted_by
    where identity.auth_support_caller() is not null
      and b.status <> 'closed'  -- as auth_resolve: a closing business is still open to support
      and g.revoked_at is null
      and g.starts_at <= now() and now() < g.expires_at
    order by g.expires_at, g.business_id
$$;

-- The functions below are the current ones with "is support" read as "is a company account": removing someone's
-- two-step sign-in, deleting a login, joining a customer's business and the membership guards must treat marketing and product accounts the same way.
create or replace function identity.auth_issue_totp_recovery_code(
    p_id uuid, p_email text, p_hmac bytea, p_ttl interval, p_max_tries int
) returns boolean
language plpgsql volatile security definer set search_path = pg_catalog, identity, pg_temp as $$
declare
    e text := lower(btrim(p_email));
    me uuid := identity.auth_support_caller();
begin
    if me is null then
        raise exception 'auth_issue_totp_recovery_code: the caller is not support with TOTP on'
            using errcode = '42501';
    end if;
    if not exists (select 1 from identity.users u
                   where u.email = e and u.totp_enabled_at is not null and u.staff_role is null) then
        perform pg_advisory_xact_lock(hashtextextended('totp_recovery:' || e, 0));
        return false;
    end if;
    perform identity.auth_issue_code(p_id, 'totp_recovery', e, p_hmac, p_ttl, p_max_tries);
    return true;
end $$;

create or replace function identity.auth_totp_recovery_target(p_code_id uuid) returns text
language sql stable security definer set search_path = pg_catalog, identity, pg_temp as $$
    select u.cognito_sub
    from identity.verification_codes v
    join identity.users u on u.email = v.email
    where v.id = p_code_id and v.purpose = 'totp_recovery'
      and v.claimed_at is not null and v.consumed_at is null and v.voided_at is null
      and u.staff_role is null and u.id <> identity.auth_support_caller()
$$;

create or replace function identity.auth_totp_recovery_complete(p_code_id uuid, p_sub text, p_audit_id uuid)
returns table (user_id uuid, email text)
language plpgsql volatile security definer set search_path = pg_catalog, identity, pg_temp as $$
#variable_conflict use_column
declare
    me uuid := identity.auth_support_caller();
    c identity.verification_codes%rowtype;
    target identity.users%rowtype;
begin
    if me is null then
        raise exception 'auth_totp_recovery_complete: the caller is not support with TOTP on'
            using errcode = '42501';
    end if;
    select * into c from identity.verification_codes v
    where v.id = p_code_id and v.purpose = 'totp_recovery'
      and v.claimed_at is not null and v.consumed_at is null and v.voided_at is null
    for update;
    if not found then
        return;
    end if;
    select * into target from identity.users u
    where u.email = c.email and u.cognito_sub = p_sub and u.staff_role is null and u.id <> me
    for update;
    if not found then
        return;
    end if;
    update identity.verification_codes set consumed_at = now() where id = c.id;
    -- TOTP already off here (a retry after this step committed once) still finishes: the
    -- provider has just removed it, and the code is spent either way.
    update identity.users set totp_enabled_at = null where id = target.id;
    update identity.sessions set revoked_at = now(), revoke_reason = 'support'
    where identity.sessions.user_id = target.id and revoked_at is null;
    insert into platform.audit_log (id, business_id, user_id, action, target_kind, target_id, data, request_id)
    values (p_audit_id, null, target.id, 'auth.totp_removed_by_support', 'user', target.id,
            jsonb_build_object('support_user_id', me::text),
            coalesce(nullif(current_setting('app.request_id', true), ''), 'unknown'));
    return query select target.id, target.email;
end $$;

create or replace function identity.auth_delete_my_login()
returns table (user_id uuid, old_sub text, old_email text)
language plpgsql volatile security definer set search_path = pg_catalog, identity, pg_temp as $$
declare
    me_id uuid;
    me_sub text;
    me_email text;
    me_support boolean;
begin
    select u.id, u.cognito_sub, u.email, u.staff_role is not null into me_id, me_sub, me_email, me_support
    from identity.users u
    where u.cognito_sub = nullif(current_setting('app.user_sub', true), '')
      and u.id = nullif(current_setting('app.user_id', true), '')::uuid
    for update;
    if me_id is null then
        return;
    end if;
    if me_support then
        raise exception using message = 'support_user', errcode = 'P0001';
    end if;
    if exists (select 1 from identity.memberships m join identity.businesses b on b.id = m.business_id
               where m.user_id = me_id and m.role = 'owner' and m.status = 'active'
                 and b.status in ('active', 'closing')) then
        raise exception using message = 'owns_business', errcode = 'P0001';
    end if;

    update identity.memberships m
    set status = 'deactivated',
        deactivated_at = coalesce(m.deactivated_at, now()),
        deactivated_by = coalesce(m.deactivated_by, me_id),
        deactivation_reason = coalesce(m.deactivation_reason, 'login deleted'),
        email = null, display_name = null, user_sub = null
    where m.user_id = me_id and m.role <> 'owner';

    update identity.sessions s set revoked_at = now(), revoke_reason = 'closure'
    where s.user_id = me_id and s.revoked_at is null;

    update identity.users u
    set email = 'deleted-' || me_id::text || '@deleted.invalid', name = null, cognito_sub = 'deleted:' || me_id::text,
        totp_enabled_at = null, due_reminders_off = true
    where u.id = me_id;

    return query select me_id, me_sub, me_email;
end
$$;

create or replace function identity.guard_support_membership() returns trigger
language plpgsql security definer set search_path = pg_catalog, identity, pg_temp as $$
declare
    support boolean;
begin
    if new.status = 'active' then
        select staff_role is not null into support from identity.users where id = new.user_id for share;
        if support then
            raise exception 'a company account can''t be a member of a business' using errcode = 'IDS01';
        end if;
    end if;
    return new;
end $$;

create or replace function identity.guard_support_flag() returns trigger
language plpgsql security definer set search_path = pg_catalog, identity, pg_temp as $$
begin
    if new.staff_role is not null and old.staff_role is null
       and exists (select 1 from identity.memberships where user_id = new.id and status = 'active') then
        raise exception 'a member of a business can''t be made a company account' using errcode = 'IDS01';
    end if;
    return new;
end $$;

create or replace function identity.auth_invitation_preview(p_token_hash text)
returns table (business_name text, role text, inviter_name text, expires_at timestamptz)
language sql stable security definer set search_path = pg_catalog, identity, pg_temp as $$
    select coalesce(i.business_name, b.name)::text, i.role::text, inviter.name, i.expires_at
    from identity.invitations i
    join identity.businesses b on b.id = i.business_id
    join identity.users me on me.id = nullif(current_setting('app.user_id', true), '')::uuid
    join identity.users inviter on inviter.id = i.invited_by_user
    where i.token_hash = p_token_hash
      and i.status = 'pending'
      and i.expires_at > now()
      and i.email = me.email
      and me.staff_role is null
      and b.status = 'active'
$$;

create or replace function identity.auth_accept_invitation(p_token_hash text, p_membership_id uuid, p_audit_id uuid)
returns uuid
language plpgsql volatile security definer set search_path = pg_catalog, identity, pg_temp as $$
declare
    me uuid := nullif(current_setting('app.user_id', true), '')::uuid;
    me_email text;
    me_support boolean;
    inv identity.invitations%rowtype;
    existing identity.memberships%rowtype;
begin
    select email, staff_role is not null into me_email, me_support from identity.users where id = me;
    if not found or me_support then
        return null;
    end if;
    select * into inv from identity.invitations where token_hash = p_token_hash for update;
    if not found or inv.email <> me_email then
        return null;
    end if;
    if inv.status = 'accepted' and inv.accepted_by_user = me then
        return inv.business_id;
    end if;
    if inv.status <> 'pending' or inv.expires_at <= now()
       or not exists (select 1 from identity.businesses where id = inv.business_id and status = 'active') then
        return null;
    end if;

    select * into existing from identity.memberships
    where business_id = inv.business_id and user_id = me for update;
    if not found then
        insert into identity.memberships (id, business_id, user_id, role)
        values (p_membership_id, inv.business_id, me, inv.role);
    elsif existing.status = 'deactivated' then
        update identity.memberships
        set status = 'active', role = inv.role,
            deactivated_at = null, deactivated_by = null, deactivation_reason = null
        where id = existing.id;
    end if;
    -- An already active member (invited before they joined some other way) keeps their row.

    update identity.invitations
    set status = 'accepted', accepted_by_user = me, accepted_at = now()
    where id = inv.id;
    insert into platform.audit_log (id, business_id, user_id, action, target_kind, target_id, data, request_id)
    values (p_audit_id, inv.business_id, me, 'member.accept', 'invitation', inv.id,
            jsonb_build_object('role', inv.role),
            coalesce(nullif(current_setting('app.request_id', true), ''), 'unknown'));
    return inv.business_id;
end $$;

-- Still as identity_auth, their owner: on RDS the master isn't a superuser, and only the owner's revoke is sure to apply.
revoke all on function identity.auth_staff_account(text), identity.auth_staff_role(), identity.auth_staff_may(text),
    identity.auth_staff_invited(text), identity.auth_staff_join(uuid),
    identity.staff_check_email(text), identity.auth_staff_email(text),
    identity.staff_invite_first_owner(uuid, text, int), identity.auth_support_open_grants() from public;
grant execute on function identity.auth_staff_account(text), identity.auth_staff_role(), identity.auth_staff_may(text),
    identity.auth_staff_invited(text), identity.auth_staff_join(uuid), identity.auth_staff_email(text),
    identity.auth_support_open_grants() to app_rw;
grant execute on function identity.guard_support_flag() to session_user;  -- to put the trigger below on users

reset role;
revoke create on schema identity from identity_auth;

create trigger users_no_member_staff after update of staff_role on identity.users
    for each row execute function identity.guard_support_flag();
