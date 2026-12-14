-- Annual return (GSTR-9) records (issue #706, docs/ANNUAL_RETURN.md): what the business said about a financial year.
-- One row per statement: the turnover answer ("up to the exemption limit" or above it), the outcome ("filed" with its
-- date and ARN, or "not required"), and "reopened" with a reason, which undoes the outcome before it. The current state
-- of a year is read from its latest rows; nothing is edited or removed, so the history stays (CLAUDE.md rule 9).
-- `seq` numbers a GSTIN-year's rows under an advisory lock taken by the writer. Additive: a new table.
create table filing.annual_return_events (
    id uuid primary key,
    business_id uuid not null,
    gstin char(15) not null,
    fy char(7) not null check (fy ~ '^[0-9]{4}-[0-9]{2}$'),
    seq int not null check (seq >= 1),
    kind text not null check (kind in ('turnover_declared', 'filed', 'not_required', 'reopened')),
    turnover_band text check (turnover_band in ('up_to_limit', 'above_limit')),
    exempt_limit numeric(18, 2) check (exempt_limit > 0),  -- the limit the answer was given against
    filed_on date,
    arn varchar(32),
    reason text,
    returns_not_counted int check (returns_not_counted >= 0),  -- the year's returns not marked filed in Kartaa then
    actor_user_id uuid not null,
    at timestamptz not null default now(),
    unique (business_id, gstin, fy, seq),
    check ((kind in ('turnover_declared', 'not_required')) = (turnover_band is not null)),
    check ((turnover_band is not null) = (exempt_limit is not null)),
    check (kind <> 'not_required' or turnover_band = 'up_to_limit'),
    check ((kind = 'filed') = (filed_on is not null) and (kind = 'filed') = (arn is not null)),
    check (kind <> 'filed' or btrim(arn) <> ''),
    check ((kind = 'reopened') = (reason is not null)),
    check (kind <> 'reopened' or btrim(reason) <> '')
);
create index annual_return_events_by_year on filing.annual_return_events (business_id, gstin, fy, seq desc);

alter table filing.annual_return_events enable row level security;
alter table filing.annual_return_events force row level security;
create policy tenant_rw on filing.annual_return_events to app_rw
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '')
    with check (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy tenant_read_ro on filing.annual_return_events for select to app_ro
    using (business_id = nullif(current_setting('app.tenant_id', true), '')::uuid
               and coalesce(current_setting('app.support_grant_id', true), '') = '');
create policy support_read on filing.annual_return_events for select to app_rw, app_ro
    using (platform.support_grant_active(business_id));
grant select, insert on filing.annual_return_events to app_rw;
grant select on filing.annual_return_events to app_ro;
create trigger annual_return_events_insert_only before update or delete on filing.annual_return_events
    for each row execute function filing.refuse_snapshot_change();
create trigger annual_return_events_no_truncate before truncate on filing.annual_return_events
    for each statement execute function filing.refuse_snapshot_change();
