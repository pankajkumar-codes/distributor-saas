-- Delete my login (issue #699 part 4). A signed-in user who owns no open business (active or closing) deletes their
-- own login: Settings > Delete my login, after a fresh sign-in and typing their email. The identity.users row stays,
-- because invoices, audit rows and other records name it, but nothing in it points at the person any more:
-- - email becomes deleted-<id>@deleted.invalid, name is cleared, cognito_sub becomes deleted:<id> (so the old
--   sub can never sign in to it again), two-step sign-in is off and reminder emails are off;
-- - every non-owner membership is deactivated ("login deleted") and loses its copied email, name and sub;
-- - every live session is revoked (reason 'closure').
-- The provider (Cognito) user is deleted by the API in the same request, before the commit (service/delete_login.py).
-- Owners must first close their businesses (part 2) or have another owner take over; support users can't use this.
-- Bound to the caller in SQL (app.user_sub and app.user_id), as identity.auth_revoke_my_sessions is.

create function identity.auth_delete_my_login()
returns table (user_id uuid, old_sub text, old_email text)
language plpgsql volatile security definer set search_path = pg_catalog, identity, pg_temp as $$
declare
    me_id uuid;
    me_sub text;
    me_email text;
    me_support boolean;
begin
    select u.id, u.cognito_sub, u.email, u.is_support into me_id, me_sub, me_email, me_support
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
grant create on schema identity to identity_auth;
alter function identity.auth_delete_my_login() owner to identity_auth;
revoke create on schema identity from identity_auth;
revoke all on function identity.auth_delete_my_login() from public;
grant execute on function identity.auth_delete_my_login() to app_rw;
