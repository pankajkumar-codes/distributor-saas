-- #955: a held invoice line whose quantity the file does not print takes the quantity the seller types. It is kept as every
-- other fix is: beside the row, with who typed it and when, and the row as the file said it is never changed.
-- #956: a zip holding one purchase bill keeps that bill beside it (its key, name and checksum), so the bill can be looked at,
-- and recognised when it is already in Purchase invoices.
-- Forward-only: the list of fixable fields grows by one, and the new columns are nullable. No row changes.

alter table imports.row_resolutions drop constraint row_resolutions_fix_field_check;
alter table imports.row_resolutions
    add constraint row_resolutions_fix_field_check check (fix_field in ('hsn', 'state', 'quantity'));

alter table imports.uploads
    add column inner_key text,
    add column inner_name text,
    add column inner_sha256 char(64) check (inner_sha256 ~ '^[0-9a-f]{64}$'),
    add constraint uploads_inner_whole check ((inner_key is null) = (inner_name is null)
                                              and (inner_key is null) = (inner_sha256 is null));
grant update (inner_key, inner_name, inner_sha256) on imports.uploads to app_rw;
