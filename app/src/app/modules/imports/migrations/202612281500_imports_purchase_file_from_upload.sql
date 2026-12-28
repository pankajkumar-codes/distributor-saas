-- #905: a bill uploaded on the sales screen (a marketplace's fee invoice) can be added to Purchases in one step. The
-- purchase file says which upload it came from, so pressing the button again gives the same file. Additive.
alter table imports.purchase_files add column source_upload_id uuid;
create unique index purchase_files_one_per_upload on imports.purchase_files (business_id, source_upload_id)
    where source_upload_id is not null;
