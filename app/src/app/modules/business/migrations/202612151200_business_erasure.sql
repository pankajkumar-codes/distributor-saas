-- Erasing a closed business on day 30 (issue #699 part 3, D-157; Pankaj 2026-12-14: everything goes, invoices
-- and filed returns included). identity.erase_closed_business, owned by erasure_owner, deletes every row of
-- one business whose owner asked to close it and whose 30 days have passed; it checks that itself and then sets
-- erasure.business to that business's id for its own transaction. Here business lets erasure_owner see and delete
-- its own rows only while that setting names their business: the column that picks a row, DELETE, and a
-- select and a delete policy per table. No other right, and no other role changes.
grant usage on schema business to erasure_owner;

grant select (business_id), delete on business.filing_frequency_history to erasure_owner;
create policy erasure_select on business.filing_frequency_history for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on business.filing_frequency_history for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on business.logos to erasure_owner;
create policy erasure_select on business.logos for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on business.logos for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on business.marketplace_channels to erasure_owner;
create policy erasure_select on business.marketplace_channels for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on business.marketplace_channels for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on business.marketplace_settings to erasure_owner;
create policy erasure_select on business.marketplace_settings for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on business.marketplace_settings for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on business.profiles to erasure_owner;
create policy erasure_select on business.profiles for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on business.profiles for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on business.series_settings to erasure_owner;
create policy erasure_select on business.series_settings for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on business.series_settings for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on business.signatures to erasure_owner;
create policy erasure_select on business.signatures for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on business.signatures for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on business.turnover_bands to erasure_owner;
create policy erasure_select on business.turnover_bands for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on business.turnover_bands for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
