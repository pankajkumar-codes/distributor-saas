-- Erasing a closed business on day 30 (issue #699 part 3, D-160; Pankaj 2026-12-14: everything goes, invoices
-- and filed returns included). identity.erase_closed_business, owned by erasure_owner, deletes every row of
-- one business whose owner asked to close it and whose 30 days have passed; it checks that itself and then sets
-- erasure.business to that business's id for its own transaction. Here identity lets erasure_owner see and delete
-- its own rows only while that setting names their business: the column that picks a row, DELETE, and a
-- select and a delete policy per table. No other right, and no other role changes.
grant usage on schema identity to erasure_owner;

grant select (business_id), delete on identity.invitations to erasure_owner;
create policy erasure_select on identity.invitations for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on identity.invitations for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on identity.memberships to erasure_owner;
create policy erasure_select on identity.memberships for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on identity.memberships for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on identity.retention_credits to erasure_owner;
create policy erasure_select on identity.retention_credits for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on identity.retention_credits for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on identity.support_grants to erasure_owner;
create policy erasure_select on identity.support_grants for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on identity.support_grants for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (tenant_id), delete on identity.audit_events to erasure_owner;
create policy erasure_select on identity.audit_events for select to erasure_owner
    using (current_setting('erasure.business', true) = tenant_id::text);
create policy erasure_delete on identity.audit_events for delete to erasure_owner
    using (current_setting('erasure.business', true) = tenant_id::text);
