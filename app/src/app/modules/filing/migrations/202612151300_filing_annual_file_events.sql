-- Uploaded files and the annual return (issue #706, docs/ANNUAL_RETURN.md section 8): what happened to a financial
-- year's uploaded files. One row per event, never edited or removed:
--   hold_on / hold_off     the business asked Kartaa to keep the year's files, or allowed deletion again (user_id: who)
--   warned_first / warned_final   a warning email was queued for one owner (user_id: that owner) for the planned
--                                 date `delete_on`; the unique index makes a second run send nothing more
--   deleted                Kartaa deleted `files` files of the year (user_id null: the daily task)
-- `on_date` is the business date (India) of the event, from the application clock. Additive: a new table.
create table filing.annual_file_events (
    id uuid primary key,
    business_id uuid not null,
    gstin char(15) not null,
    fy char(7) not null check (fy ~ '^[0-9]{4}-[0-9]{2}$'),
    kind text not null check (kind in ('hold_on', 'hold_off', 'warned_first', 'warned_final', 'deleted')),
    on_date date not null,
    delete_on date,
    files int check (files >= 0),
    user_id uuid,
    at timestamptz not null default now(),
    check ((kind in ('hold_on', 'hold_off')) = (delete_on is null)),
    check ((kind in ('hold_on', 'hold_off')) = (files is null)),
    check ((kind = 'deleted') = (user_id is null))
);
create index annual_file_events_by_year on filing.annual_file_events (business_id, gstin, fy, at);
create unique index annual_file_events_one_warning on filing.annual_file_events
    (business_id, gstin, fy, kind, delete_on, user_id) where kind in ('warned_first', 'warned_final');

alter table filing.annual_file_events enable row level security;
alter table filing.annual_file_events force row level security;
create policy tenant_rw on filing.annual_file_events to app_rw
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '')
    with check (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy tenant_read_ro on filing.annual_file_events for select to app_ro
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy support_read on filing.annual_file_events for select to app_rw, app_ro
    using (platform.support_grant_active(business_id));
grant select, insert on filing.annual_file_events to app_rw;
grant select on filing.annual_file_events to app_ro;
create trigger annual_file_events_insert_only before update or delete on filing.annual_file_events
    for each row execute function filing.refuse_snapshot_change();
create trigger annual_file_events_no_truncate before truncate on filing.annual_file_events
    for each statement execute function filing.refuse_snapshot_change();

-- Erasing a closed business (issue #699 part 3, D-160) takes these rows too: the same grant and policies as
-- filing's other tables (202612151200), and refuse_snapshot_change already lets that one delete through.
grant select (business_id), delete on filing.annual_file_events to erasure_owner;
create policy erasure_select on filing.annual_file_events for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on filing.annual_file_events for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
