-- How customers open Kartaa (issue #808). Additive only.
--
-- One row per user, month, way of opening and kind of device: "this person opened Kartaa this month from a phone
-- browser on Android". Nothing finer: no time of day, no count of visits, no IP, no raw User-Agent, no device model.
-- The API sorts each foreground refresh into the fixed groups below (service/usage.py) and calls
-- identity.auth_note_usage; a repeat in the same month changes nothing.
--
-- Only identity_auth's functions touch the table (as identity.sessions). No app role can read it yet: the owner-only
-- page that will show counts (never rows) comes in its own change, with its own access rules. Rows go when the login
-- is deleted (trigger below) and after 24 whole months (pruned when a new row is written).

create table identity.usage_months (
    month date not null check (month = date_trunc('month', month)::date),
    user_id uuid not null references identity.users (id),
    channel text not null check (channel in ('computer_browser', 'phone_browser', 'installed', 'android_app')),
    os text not null check (os in ('android', 'ios', 'windows', 'mac', 'other')),
    primary key (month, user_id, channel, os)
);
create index usage_months_user on identity.usage_months (user_id);

alter table identity.usage_months enable row level security;
alter table identity.usage_months force row level security;
create policy usage_months_auth on identity.usage_months to identity_auth using (true) with check (true);
grant select, insert, delete on identity.usage_months to identity_auth;

grant create on schema identity to identity_auth;
set role identity_auth;

-- Called on a foreground refresh, after identity.auth_resolve accepted the session. Writes for the session's own
-- user only: the user is found from the same key and sub the resolver checked, and a revoked, idle or expired
-- session writes nothing.
create function identity.auth_note_usage(
    p_key_kind text, p_key_value text, p_sub text, p_channel text, p_os text
) returns void
language plpgsql volatile security definer set search_path = pg_catalog, identity, pg_temp as $$
declare
    me uuid;
    added int;
begin
    select u.id into me
    from identity.users u
    join identity.sessions s on s.user_id = u.id and s.key_kind = p_key_kind and s.key_value = p_key_value
    where u.cognito_sub = p_sub
      and s.revoked_at is null and s.absolute_expires_at > now()
      and s.last_activity_at >= now() - interval '24 hours';
    if me is null then
        return;
    end if;
    insert into identity.usage_months (month, user_id, channel, os)
    values (date_trunc('month', now())::date, me, p_channel, p_os)
    on conflict do nothing;
    get diagnostics added = row_count;
    if added > 0 then
        delete from identity.usage_months where month < (date_trunc('month', now()) - interval '24 months')::date;
    end if;
end $$;

-- Delete my login (202612151300) turns cognito_sub into deleted:<id>; the person's usage rows go with it.
create function identity.usage_forget_deleted_login() returns trigger
language plpgsql security definer set search_path = pg_catalog, identity, pg_temp as $$
begin
    delete from identity.usage_months where user_id = new.id;
    return null;
end $$;

reset role;
revoke create on schema identity from identity_auth;

create trigger usage_forget_deleted_login
    after update of cognito_sub on identity.users
    for each row when (new.cognito_sub like 'deleted:%' and old.cognito_sub is distinct from new.cognito_sub)
    execute function identity.usage_forget_deleted_login();

revoke all on function identity.auth_note_usage(text, text, text, text, text) from public;
revoke all on function identity.usage_forget_deleted_login() from public;
grant execute on function identity.auth_note_usage(text, text, text, text, text) to app_rw;
