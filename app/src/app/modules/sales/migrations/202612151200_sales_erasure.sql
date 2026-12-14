-- Erasing a closed business on day 30 (issue #699 part 3, D-157; Pankaj 2026-12-14: everything goes, invoices
-- and filed returns included). identity.erase_closed_business, owned by erasure_owner, deletes every row of
-- one business whose owner asked to close it and whose 30 days have passed; it checks that itself and then sets
-- erasure.business to that business's id for its own transaction. Here sales lets erasure_owner see and delete
-- its own rows only while that setting names their business: the column that picks a row, DELETE, and a
-- select and a delete policy per table. No other right, and no other role changes.
grant usage on schema sales to erasure_owner;

grant select (business_id), delete on sales.document_cancellations to erasure_owner;
create policy erasure_select on sales.document_cancellations for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on sales.document_cancellations for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on sales.document_line_taxes to erasure_owner;
create policy erasure_select on sales.document_line_taxes for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on sales.document_line_taxes for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on sales.document_lines to erasure_owner;
create policy erasure_select on sales.document_lines for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on sales.document_lines for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on sales.documents to erasure_owner;
create policy erasure_select on sales.documents for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on sales.documents for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on sales.draft_lines to erasure_owner;
create policy erasure_select on sales.draft_lines for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on sales.draft_lines for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on sales.drafts to erasure_owner;
create policy erasure_select on sales.drafts for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on sales.drafts for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on sales.number_series to erasure_owner;
create policy erasure_select on sales.number_series for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on sales.number_series for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on sales.payment_removals to erasure_owner;
create policy erasure_select on sales.payment_removals for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on sales.payment_removals for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on sales.payment_settings to erasure_owner;
create policy erasure_select on sales.payment_settings for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on sales.payment_settings for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on sales.payments to erasure_owner;
create policy erasure_select on sales.payments for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on sales.payments for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on sales.pos_overrides to erasure_owner;
create policy erasure_select on sales.pos_overrides for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on sales.pos_overrides for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

-- The insert-only and open-draft guards let that one delete through, and nothing else.

create or replace function sales.guard_draft_open()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'sales', 'pg_temp'
AS $function$
begin
    -- Erasing a closed business (issue #699): only identity.erase_closed_business, as erasure_owner, for the
    -- one business it has checked is due. Every other delete, update and caller is refused as before.
    if tg_op = 'DELETE' then
        if current_user = 'erasure_owner' and current_setting('erasure.business', true) = old.business_id::text then
            return old;
        end if;
    end if;
    if old.status <> 'open' then
        raise exception 'draft % is % and cannot be changed or deleted', old.id, old.status
            using errcode = 'SDR01';
    end if;
    return case tg_op when 'DELETE' then old else new end;
end
$function$;

create or replace function sales.guard_draft_lines_open()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'sales', 'pg_temp'
AS $function$
declare
    parent_status text;
begin
    -- Erasing a closed business (issue #699): only identity.erase_closed_business, as erasure_owner, for the
    -- one business it has checked is due. Every other delete, update and caller is refused as before.
    if tg_op = 'DELETE' then
        if current_user = 'erasure_owner' and current_setting('erasure.business', true) = old.business_id::text then
            return old;
        end if;
    end if;
    select status into parent_status from sales.drafts
        where id = coalesce(new.draft_id, old.draft_id) and business_id = coalesce(new.business_id, old.business_id)
        for share;  -- so the draft can't be finalized while a line is being written
    if parent_status is not null and parent_status <> 'open' then
        raise exception 'the draft is % and its lines cannot be changed', parent_status using errcode = 'SDR01';
    end if;
    return case tg_op when 'DELETE' then old else new end;
end
$function$;

create or replace function sales.refuse_change()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
begin
    -- Erasing a closed business (issue #699): only identity.erase_closed_business, as erasure_owner, for the
    -- one business it has checked is due. Every other delete, update and caller is refused as before.
    if tg_op = 'DELETE' then
        if current_user = 'erasure_owner' and current_setting('erasure.business', true) = old.business_id::text then
            return old;
        end if;
    end if;
    raise exception '% is insert-only', tg_table_name using errcode = 'SDC01';
end
$function$;
