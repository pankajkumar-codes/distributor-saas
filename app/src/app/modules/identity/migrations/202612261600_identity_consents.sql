-- Accepting the terms, and agreeing to tips and offers (issue #833). Additive only.
--
-- identity.users.tips_opt_in is the person's choice now: may we email them tips and offers? Lists for such emails read
-- this column and nothing else. False for everyone already signed up: nobody has been asked.
--
-- identity.consents is the proof behind it, only ever added to: one row each time a person accepts the terms or answers
-- about tips and offers, with the words they were shown. People who signed up before this have no 'terms' row: they
-- accepted by the sentence on the old sign-up page.
alter table identity.users add column tips_opt_in boolean not null default false;

-- app_rw may set only this column, and users_self_update keeps it to the caller's own row.
grant update (tips_opt_in) on identity.users to app_rw;

create table identity.consents (
    id uuid primary key,
    user_id uuid not null references identity.users (id),
    kind text not null check (kind in ('terms', 'tips')),
    agreed boolean not null,
    wording text not null check (length(wording) between 1 and 500),
    version text check (length(version) <= 20),
    -- Where it was answered: the sign-up page, a question inside Kartaa later on, or Settings.
    source text not null check (source in ('signup', 'ask', 'settings')),
    created_at timestamptz not null default now(),
    -- A terms row is an acceptance and names the version accepted.
    check (kind <> 'terms' or (agreed and version is not null))
);
create index consents_user on identity.consents (user_id, kind, created_at);

alter table identity.consents enable row level security;
alter table identity.consents force row level security;
create policy consents_self on identity.consents for select to app_rw
    using (user_id = nullif(current_setting('app.user_id', true), '')::uuid);
create policy consents_self_add on identity.consents for insert to app_rw
    with check (user_id = nullif(current_setting('app.user_id', true), '')::uuid);
grant select, insert on identity.consents to app_rw;

-- Delete my login (202612151300) turns cognito_sub into deleted:<id>. No email address is left to write to, so the
-- choice goes off with it. The consents rows stay, pointing at a user row that no longer names anyone.
create function identity.tips_off_for_deleted_login() returns trigger
language plpgsql set search_path = pg_catalog, pg_temp as $$
begin
    new.tips_opt_in := false;
    return new;
end $$;
revoke all on function identity.tips_off_for_deleted_login() from public;

create trigger tips_off_for_deleted_login
    before update of cognito_sub on identity.users
    for each row when (new.cognito_sub like 'deleted:%')
    execute function identity.tips_off_for_deleted_login();
