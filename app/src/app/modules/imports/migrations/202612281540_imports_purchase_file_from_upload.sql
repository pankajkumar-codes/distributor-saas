-- #905: a bill uploaded on the sales screen (such as a marketplace's fee invoice) can be added to Purchases in one
-- press. The purchase file remembers the upload it was copied from, so pressing again gives the same file, never a
-- second copy of the bill. Null for every file uploaded on the Purchases screen. Forward-only and additive.
alter table imports.purchase_files add column source_upload_id uuid;
create unique index purchase_files_one_per_upload on imports.purchase_files (business_id, source_upload_id)
    where source_upload_id is not null;

grant update (source_upload_id) on imports.purchase_files to app_rw;
