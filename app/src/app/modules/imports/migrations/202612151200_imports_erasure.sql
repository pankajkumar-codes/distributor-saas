-- Erasing a closed business on day 30 (issue #699 part 3, D-157; Pankaj 2026-12-14: everything goes, invoices
-- and filed returns included). identity.erase_closed_business, owned by erasure_owner, deletes every row of
-- one business whose owner asked to close it and whose 30 days have passed; it checks that itself and then sets
-- erasure.business to that business's id for its own transaction. Here imports lets erasure_owner see and delete
-- its own rows only while that setting names their business: the column that picks a row, DELETE, and a
-- select and a delete policy per table. No other right, and no other role changes.
grant usage on schema imports to erasure_owner;

grant select (business_id), delete on imports.bundle_choices to erasure_owner;
create policy erasure_select on imports.bundle_choices for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on imports.bundle_choices for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on imports.bundle_files to erasure_owner;
create policy erasure_select on imports.bundle_files for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on imports.bundle_files for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on imports.bundle_uploads to erasure_owner;
create policy erasure_select on imports.bundle_uploads for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on imports.bundle_uploads for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on imports.bundles to erasure_owner;
create policy erasure_select on imports.bundles for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on imports.bundles for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on imports.document_lines to erasure_owner;
create policy erasure_select on imports.document_lines for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on imports.document_lines for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on imports.documents to erasure_owner;
create policy erasure_select on imports.documents for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on imports.documents for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on imports.gstr2b_files to erasure_owner;
create policy erasure_select on imports.gstr2b_files for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on imports.gstr2b_files for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on imports.gstr2b_records to erasure_owner;
create policy erasure_select on imports.gstr2b_records for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on imports.gstr2b_records for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on imports.import_rows to erasure_owner;
create policy erasure_select on imports.import_rows for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on imports.import_rows for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on imports.import_runs to erasure_owner;
create policy erasure_select on imports.import_runs for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on imports.import_runs for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on imports.payout_files to erasure_owner;
create policy erasure_select on imports.payout_files for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on imports.payout_files for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on imports.payout_lines to erasure_owner;
create policy erasure_select on imports.payout_lines for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on imports.payout_lines for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on imports.period_confirmations to erasure_owner;
create policy erasure_select on imports.period_confirmations for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on imports.period_confirmations for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on imports.purchase_draft_lines to erasure_owner;
create policy erasure_select on imports.purchase_draft_lines for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on imports.purchase_draft_lines for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on imports.purchase_drafts to erasure_owner;
create policy erasure_select on imports.purchase_drafts for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on imports.purchase_drafts for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on imports.purchase_files to erasure_owner;
create policy erasure_select on imports.purchase_files for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on imports.purchase_files for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on imports.purchase_notes to erasure_owner;
create policy erasure_select on imports.purchase_notes for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on imports.purchase_notes for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on imports.purchase_review_lines to erasure_owner;
create policy erasure_select on imports.purchase_review_lines for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on imports.purchase_review_lines for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on imports.purchase_reviews to erasure_owner;
create policy erasure_select on imports.purchase_reviews for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on imports.purchase_reviews for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on imports.row_resolutions to erasure_owner;
create policy erasure_select on imports.row_resolutions for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on imports.row_resolutions for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

grant select (business_id), delete on imports.uploads to erasure_owner;
create policy erasure_select on imports.uploads for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_delete on imports.uploads for delete to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);

-- The insert-only and open-draft guards let that one delete through, and nothing else.

create or replace function imports.refuse_change()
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
    raise exception 'imports confirmed documents are insert-only' using errcode = '55000';
end $function$;

create or replace function imports.refuse_bundle_change()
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
    raise exception 'imports bundle records are insert-only' using errcode = '55000';
end $function$;
