-- #957, D-227: a scan or photo of the seller's own invoice sent by the ordinary upload or in a zip is read by AI, like one
-- sent on the photo card. Forward-only and additive.
--
-- - source_upload_id: the upload the file is. One AI file per upload, so an update or a repeat never sends it again.
-- - ai_reads: how many times the paid reader was asked for this file (a seller may ask again after a failure), so the
--   monthly cap counts every call. A file read before this column has 0 here and an ai_read_at, and counts as one.

alter table imports.own_ai_files add column source_upload_id uuid;
create unique index own_ai_files_one_per_upload on imports.own_ai_files (business_id, source_upload_id)
    where source_upload_id is not null;
alter table imports.own_ai_files add column ai_reads integer not null default 0
    constraint own_ai_files_ai_reads_not_negative check (ai_reads >= 0);

grant update (ai_reads) on imports.own_ai_files to app_rw;
