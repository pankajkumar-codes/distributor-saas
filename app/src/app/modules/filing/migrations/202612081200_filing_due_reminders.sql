-- Due-date reminder emails (issue #616, D-143): which reminder went to which owner, so each owner gets at most one
-- email per return and kind ("soon": due in 3 days or fewer; "overdue": up to 7 days past the due date), however
-- often the daily task runs. A row is written in the same transaction that queues the email (after commit), so a
-- second run finds it and sends nothing. Insert-only: a row is a fact that an email was queued. Additive: a new table.
create table filing.due_reminders (
    id uuid primary key,
    business_id uuid not null,
    user_id uuid not null,
    gstin char(15) not null,
    form text not null check (form in ('GSTR1', 'GSTR3B', 'IFF', 'PMT06')),
    period_start date not null,
    period_end date not null,
    kind text not null check (kind in ('soon', 'overdue')),
    due_date date not null,
    created_at timestamptz not null default now(),
    unique (business_id, user_id, gstin, form, period_start, period_end, kind)
);

alter table filing.due_reminders enable row level security;
alter table filing.due_reminders force row level security;
create policy tenant_rw on filing.due_reminders to app_rw
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '')
    with check (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
grant select, insert on filing.due_reminders to app_rw;
create trigger due_reminders_insert_only before update or delete on filing.due_reminders
    for each row execute function filing.refuse_snapshot_change();
create trigger due_reminders_no_truncate before truncate on filing.due_reminders
    for each statement execute function filing.refuse_snapshot_change();
