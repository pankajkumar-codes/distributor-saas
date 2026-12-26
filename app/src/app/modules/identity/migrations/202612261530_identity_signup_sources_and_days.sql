-- Recording for the team's metrics dashboards: where sign-ups come from, which days people use Kartaa, and how many
-- sign-up codes go out each day. Additive only; nothing here can be rebuilt later from other tables.
--
-- identity.signup_sources: one row per customer login, written once at sign-up. The campaign tags of the link they
--   came by (utm_source, utm_medium, utm_campaign), the web address of the site that sent them (its host name only,
--   never the full address), and which "Start with" card they picked. Each value is a short tag, checked below; no
--   IP, no User-Agent, nothing typed by the person.
-- identity.usage_days: one row per customer login and India date (from the API's clock) they opened Kartaa in the foreground, beside
--   the monthly row of 202612260900. Nothing finer: no time, no count, no device.
-- identity.signup_steps: a count per day and step, with no person in it. 'code_sent' is counted when a sign-up code
--   goes to a new email; 'page_opened' is reserved for the public-site visit counts that come in their own change.
--
-- As identity.usage_months, only identity_auth's functions touch the rows, no app role reads them, and the team
-- dashboards read only counts through their own gated functions. A deleted login takes its rows with it; day rows
-- older than 24 whole months are pruned when a new one is written.

create table identity.signup_sources (
    user_id uuid primary key references identity.users (id),
    source text check (source ~ '^[a-z0-9][a-z0-9._+-]{0,59}$'),
    medium text check (medium ~ '^[a-z0-9][a-z0-9._+-]{0,59}$'),
    campaign text check (campaign ~ '^[a-z0-9][a-z0-9._+-]{0,59}$'),
    referrer text check (referrer ~ '^[a-z0-9]([a-z0-9-]{0,62}\.)+[a-z]{2,24}$' and length(referrer) <= 253),
    start text check (start in ('gst', 'invoices', 'both', 'marketplace')),
    created_at timestamptz not null default now()
);

create table identity.usage_days (
    day date not null,
    user_id uuid not null references identity.users (id),
    primary key (day, user_id)
);
create index usage_days_user on identity.usage_days (user_id);

create table identity.signup_steps (
    day date not null,
    step text not null check (step in ('page_opened', 'code_sent')),
    n integer not null check (n >= 0),
    primary key (day, step)
);

alter table identity.signup_sources enable row level security;
alter table identity.signup_sources force row level security;
create policy signup_sources_auth on identity.signup_sources to identity_auth using (true) with check (true);
grant select, insert, delete on identity.signup_sources to identity_auth;

alter table identity.usage_days enable row level security;
alter table identity.usage_days force row level security;
create policy usage_days_auth on identity.usage_days to identity_auth using (true) with check (true);
grant select, insert, delete on identity.usage_days to identity_auth;

alter table identity.signup_steps enable row level security;
alter table identity.signup_steps force row level security;
create policy signup_steps_auth on identity.signup_steps to identity_auth using (true) with check (true);
grant select, insert, update on identity.signup_steps to identity_auth;

grant create on schema identity to identity_auth;
set role identity_auth;

-- 202612260900's identity.auth_note_usage, with the day added: the same checks (the session's own user only, a live
-- session only), the same monthly row, and the day row. `p_day` is the India date from the API's clock (Clock.today()),
-- because SQL never decides a date here (LLD-0 §3.5). The API calls this one from now on; the five-argument function
-- stays as it was, unused.
create function identity.auth_note_usage(
    p_key_kind text, p_key_value text, p_sub text, p_channel text, p_os text, p_day date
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
    values (date_trunc('month', p_day)::date, me, p_channel, p_os)
    on conflict do nothing;
    get diagnostics added = row_count;
    if added > 0 then
        delete from identity.usage_months where month < (date_trunc('month', p_day) - interval '24 months')::date;
    end if;
    insert into identity.usage_days (day, user_id) values (p_day, me) on conflict do nothing;
    get diagnostics added = row_count;
    if added > 0 then
        delete from identity.usage_days where day < (date_trunc('month', p_day) - interval '24 months')::date;
    end if;
end $$;

-- Called once in the sign-up transaction, after the new user is bound (uow.become_user). Writes only for that user,
-- only for a customer login made in the last hour, and only once: a later call changes nothing.
create function identity.auth_note_signup_source(
    p_source text, p_medium text, p_campaign text, p_referrer text, p_start text
) returns void
language plpgsql volatile security definer set search_path = pg_catalog, identity, pg_temp as $$
declare
    me uuid;
begin
    select u.id into me
    from identity.users u
    where u.id = nullif(current_setting('app.user_id', true), '')::uuid
      and u.cognito_sub = current_setting('app.user_sub', true)
      and u.staff_role is null
      and u.created_at > now() - interval '1 hour';
    if me is null then
        return;
    end if;
    insert into identity.signup_sources (user_id, source, medium, campaign, referrer, start)
    values (me, p_source, p_medium, p_campaign, p_referrer, p_start)
    on conflict do nothing;
end $$;

-- One more of this step on `p_day` (the API's India date). No person is named.
create function identity.auth_count_signup_step(p_step text, p_day date) returns void
language sql volatile security definer set search_path = pg_catalog, identity, pg_temp as $$
    insert into identity.signup_steps (day, step, n)
    values (p_day, p_step, 1)
    on conflict (day, step) do update set n = identity.signup_steps.n + 1;
$$;

-- 202612260900's trigger function, now also removing the day rows and the sign-up source.
create or replace function identity.usage_forget_deleted_login() returns trigger
language plpgsql security definer set search_path = pg_catalog, identity, pg_temp as $$
begin
    delete from identity.usage_months where user_id = new.id;
    delete from identity.usage_days where user_id = new.id;
    delete from identity.signup_sources where user_id = new.id;
    return null;
end $$;

reset role;
revoke create on schema identity from identity_auth;

revoke all on function identity.auth_note_signup_source(text, text, text, text, text) from public;
revoke all on function identity.auth_note_usage(text, text, text, text, text, date) from public;
revoke all on function identity.auth_count_signup_step(text, date) from public;
grant execute on function identity.auth_note_signup_source(text, text, text, text, text) to app_rw;
grant execute on function identity.auth_note_usage(text, text, text, text, text, date) to app_rw;
grant execute on function identity.auth_count_signup_step(text, date) to app_rw;
