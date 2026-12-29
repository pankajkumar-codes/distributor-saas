-- #954, D-224: a bill added under the wrong section (goods the business will sell, or setup and business use) can be
-- moved to the other one while it is not confirmed yet. The section stays the file's own column; this only lets the app
-- change it. Confirmed reviews keep the section they were confirmed under and are never changed. Forward-only, additive.
grant update (purpose) on imports.purchase_files to app_rw;
