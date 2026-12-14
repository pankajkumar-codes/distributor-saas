-- Erasing a closed business on day 30 (issue #699 part 3, D-160; Pankaj 2026-12-14: everything goes, invoices
-- and filed returns included). identity.erase_closed_business, owned by erasure_owner, deletes every row of
-- one business whose owner asked to close it and whose 30 days have passed; it checks that itself and then sets
-- erasure.business to that business's id for its own transaction. Here filing lets erasure_owner see and delete
-- its own rows only while that setting names their business: the column that picks a row, DELETE, and a
-- select and a delete policy per table. No other right, and no other role changes.
grant usage on schema filing to erasure_owner;

grant select (business_id), delete on filing.annual_return_events to erasure_owner;
create policy erasure_select on filing.annual_return_events for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on filing.annual_return_events for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on filing.check_acceptances to erasure_owner;
create policy erasure_select on filing.check_acceptances for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on filing.check_acceptances for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on filing.due_reminders to erasure_owner;
create policy erasure_select on filing.due_reminders for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on filing.due_reminders for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on filing.export_files to erasure_owner;
create policy erasure_select on filing.export_files for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on filing.export_files for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on filing.instance_events to erasure_owner;
create policy erasure_select on filing.instance_events for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on filing.instance_events for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on filing.period_confirmations to erasure_owner;
create policy erasure_select on filing.period_confirmations for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on filing.period_confirmations for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on filing.period_export_files to erasure_owner;
create policy erasure_select on filing.period_export_files for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on filing.period_export_files for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on filing.period_exports to erasure_owner;
create policy erasure_select on filing.period_exports for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on filing.period_exports for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on filing.return_instances to erasure_owner;
create policy erasure_select on filing.return_instances for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on filing.return_instances for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on filing.return_snapshots to erasure_owner;
create policy erasure_select on filing.return_snapshots for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on filing.return_snapshots for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on filing.snapshot_acceptances to erasure_owner;
create policy erasure_select on filing.snapshot_acceptances for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on filing.snapshot_acceptances for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on filing.snapshot_lines to erasure_owner;
create policy erasure_select on filing.snapshot_lines for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on filing.snapshot_lines for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on filing.snapshot_members to erasure_owner;
create policy erasure_select on filing.snapshot_members for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on filing.snapshot_members for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on filing.table13_confirmations to erasure_owner;
create policy erasure_select on filing.table13_confirmations for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on filing.table13_confirmations for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on filing.table13_rows to erasure_owner;
create policy erasure_select on filing.table13_rows for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on filing.table13_rows for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on filing.worksheet_entries to erasure_owner;
create policy erasure_select on filing.worksheet_entries for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on filing.worksheet_entries for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on filing.worksheet_versions to erasure_owner;
create policy erasure_select on filing.worksheet_versions for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on filing.worksheet_versions for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

-- The insert-only and open-draft guards let that one delete through, and nothing else.

create or replace function filing.refuse_change()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
begin
    -- Erasing a closed business (issue #699): only identity.erase_closed_business, as erasure_owner, for the
    -- one business it has checked is due. Every other delete, update and caller is refused as before.
    if tg_op = 'DELETE' then
        if current_user = 'erasure_owner' and current_setting('erasure.business', true) = old.business_id::text then
            return old;
        end if;
    end if;
    raise exception 'filing acceptances and snapshots are insert-only' using errcode = '55000';
end $function$;

create or replace function filing.refuse_snapshot_change()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
begin
    -- Erasing a closed business (issue #699): only identity.erase_closed_business, as erasure_owner, for the
    -- one business it has checked is due. Every other delete, update and caller is refused as before.
    if tg_op = 'DELETE' then
        if current_user = 'erasure_owner' and current_setting('erasure.business', true) = old.business_id::text then
            return old;
        end if;
    end if;
    raise exception 'filing snapshots are insert-only' using errcode = '55000';
end $function$;

create or replace function filing.refuse_worksheet_change()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
begin
    -- Erasing a closed business (issue #699): only identity.erase_closed_business, as erasure_owner, for the
    -- one business it has checked is due. Every other delete, update and caller is refused as before.
    if tg_op = 'DELETE' then
        if current_user = 'erasure_owner' and current_setting('erasure.business', true) = old.business_id::text then
            return old;
        end if;
    end if;
    raise exception 'filing worksheets are insert-only' using errcode = '55000';
end $function$;
