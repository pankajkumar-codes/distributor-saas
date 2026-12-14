-- Erasing a closed business on day 30 (issue #699 part 3, D-157; Pankaj 2026-12-14: everything goes, invoices
-- and filed returns included). identity.erase_closed_business, owned by erasure_owner, deletes every row of
-- one business whose owner asked to close it and whose 30 days have passed; it checks that itself and then sets
-- erasure.business to that business's id for its own transaction. Here catalog lets erasure_owner see and delete
-- its own rows only while that setting names their business: the column that picks a row, DELETE, and a
-- select and a delete policy per table. No other right, and no other role changes.
grant usage on schema catalog to erasure_owner;

grant select (business_id), delete on catalog.customers to erasure_owner;
create policy erasure_select on catalog.customers for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on catalog.customers for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on catalog.import_rows to erasure_owner;
create policy erasure_select on catalog.import_rows for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on catalog.import_rows for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on catalog.import_runs to erasure_owner;
create policy erasure_select on catalog.import_runs for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on catalog.import_runs for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on catalog.product_rate_confirmations to erasure_owner;
create policy erasure_select on catalog.product_rate_confirmations for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on catalog.product_rate_confirmations for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on catalog.product_rate_voids to erasure_owner;
create policy erasure_select on catalog.product_rate_voids for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on catalog.product_rate_voids for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on catalog.product_rates to erasure_owner;
create policy erasure_select on catalog.product_rates for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on catalog.product_rates for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on catalog.products to erasure_owner;
create policy erasure_select on catalog.products for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on catalog.products for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on catalog.stock_movements to erasure_owner;
create policy erasure_select on catalog.stock_movements for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on catalog.stock_movements for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

-- The insert-only and open-draft guards let that one delete through, and nothing else.

create or replace function catalog.stock_movements_insert_only()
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
    raise exception 'catalog.stock_movements is insert-only: reverse a movement with a new row'
        using errcode = 'restrict_violation';
end
$function$;
