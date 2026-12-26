-- The owner's Team page (D-187): who is on the company team, adding a hire by email and role, changing a role, and
-- removing someone. Every function acts for the bound caller and does nothing unless identity.auth_staff_may('team'),
-- which is the owner with two-step sign-in on. The owner can't change or remove themselves, so one owner always stays.
alter table identity.staff_invites add constraint staff_invites_days check (expires_at <= created_at + interval '31 days');

grant create on schema identity to identity_auth;
set role identity_auth;

create function identity.auth_staff_team()
returns table (id uuid, joined boolean, email text, role text, two_step boolean, since timestamptz,
               expires_at timestamptz, me boolean)
language sql stable security definer set search_path = pg_catalog, identity, pg_temp as $$
    select u.id, true, u.email, u.staff_role, u.totp_enabled_at is not null, u.created_at, null::timestamptz,
           u.id = nullif(current_setting('app.user_id', true), '')::uuid
    from identity.users u
    where identity.auth_staff_may('team') and u.staff_role is not null and u.cognito_sub not like 'deleted:%'
    union all
    select i.id, false, i.email, i.role, false, i.created_at, i.expires_at, false
    from identity.staff_invites i
    where identity.auth_staff_may('team') and i.accepted_at is null and i.revoked_at is null
$$;

-- Adds an invitation, replacing an earlier open one for the same email. IDS03 and IDS04 as in staff_check_email.
create function identity.auth_staff_invite(p_id uuid, p_email text, p_role text, p_days int) returns timestamptz
language plpgsql volatile security definer set search_path = pg_catalog, identity, pg_temp as $$
declare
    e text := lower(btrim(p_email));
    until timestamptz := now() + make_interval(days => p_days);
begin
    if not identity.auth_staff_may('team') then
        raise exception 'auth_staff_invite: the caller may not manage the team' using errcode = '42501';
    end if;
    perform pg_advisory_xact_lock(hashtextextended('staff_invite:' || e, 0));
    perform identity.staff_check_email(e);
    update identity.staff_invites set revoked_at = now()
    where email = e and accepted_at is null and revoked_at is null;
    insert into identity.staff_invites (id, email, role, created_by, expires_at)
    values (p_id, e, p_role, nullif(current_setting('app.user_id', true), '')::uuid, until);
    return until;
end $$;

create function identity.auth_staff_cancel_invite(p_id uuid) returns boolean
language plpgsql volatile security definer set search_path = pg_catalog, identity, pg_temp as $$
begin
    update identity.staff_invites set revoked_at = now()
    where id = p_id and accepted_at is null and revoked_at is null and identity.auth_staff_may('team');
    return found;
end $$;

-- The role before the change, or null: not on the team, or the caller themselves.
create function identity.auth_staff_set_role(p_user_id uuid, p_role text) returns text
language plpgsql volatile security definer set search_path = pg_catalog, identity, pg_temp as $$
declare
    was text;
begin
    select u.staff_role into was from identity.users u
    where u.id = p_user_id and u.staff_role is not null and u.cognito_sub not like 'deleted:%'
      and u.id <> nullif(current_setting('app.user_id', true), '')::uuid and identity.auth_staff_may('team')
    for update;
    if found then
        update identity.users set staff_role = p_role where id = p_user_id;
    end if;
    return was;
end $$;

-- Ends someone's access for good: every session ends and the login stops existing, as identity.auth_delete_my_login
-- does for a customer, so the email can be used again. The row stays, because grants and audit rows name it; the
-- accepted invitation keeps the email and who it was. The API deletes the provider user in the same request.
create function identity.auth_staff_remove(p_user_id uuid) returns text
language plpgsql volatile security definer set search_path = pg_catalog, identity, pg_temp as $$
declare
    old_sub text;
begin
    select u.cognito_sub into old_sub from identity.users u
    where u.id = p_user_id and u.staff_role is not null and u.cognito_sub not like 'deleted:%'
      and u.id <> nullif(current_setting('app.user_id', true), '')::uuid and identity.auth_staff_may('team')
    for update;
    if not found then
        return null;
    end if;
    update identity.sessions set revoked_at = now(), revoke_reason = 'closure'
    where user_id = p_user_id and revoked_at is null;
    update identity.users
    set email = 'deleted-' || id::text || '@deleted.invalid', name = null, cognito_sub = 'deleted:' || id::text,
        totp_enabled_at = null
    where id = p_user_id;
    return old_sub;
end $$;

revoke all on function identity.auth_staff_team(), identity.auth_staff_invite(uuid, text, text, int),
    identity.auth_staff_cancel_invite(uuid), identity.auth_staff_set_role(uuid, text),
    identity.auth_staff_remove(uuid) from public;
grant execute on function identity.auth_staff_team(), identity.auth_staff_invite(uuid, text, text, int),
    identity.auth_staff_cancel_invite(uuid), identity.auth_staff_set_role(uuid, text),
    identity.auth_staff_remove(uuid) to app_rw;

reset role;
revoke create on schema identity from identity_auth;
