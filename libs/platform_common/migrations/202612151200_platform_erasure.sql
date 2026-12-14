-- Erasing a closed business on day 30 (issue #699 part 3, D-160; Pankaj 2026-12-14: everything goes, invoices
-- and filed returns included). identity.erase_closed_business, owned by erasure_owner, deletes every row of
-- one business whose owner asked to close it and whose 30 days have passed; it checks that itself and then sets
-- erasure.business to that business's id for its own transaction. Here platform lets erasure_owner see and delete
-- its own rows only while that setting names their business: the column that picks a row, DELETE, and a
-- select and a delete policy per table. No other right, and no other role changes.
grant usage on schema platform to erasure_owner;

grant select (business_id, action), delete on platform.audit_log to erasure_owner;
create policy erasure_select on platform.audit_log for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on platform.audit_log for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on platform.jobs to erasure_owner;
create policy erasure_select on platform.jobs for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on platform.jobs for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on platform.outbox to erasure_owner;
create policy erasure_select on platform.outbox for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on platform.outbox for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (scope), delete on platform.idempotency_keys to erasure_owner;
create policy erasure_select on platform.idempotency_keys for select to erasure_owner
    using (current_setting('erasure.business', true) = scope::text);
create policy erasure_delete on platform.idempotency_keys for delete to erasure_owner
    using (current_setting('erasure.business', true) = scope::text);
