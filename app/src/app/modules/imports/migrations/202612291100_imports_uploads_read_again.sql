-- #935: an upload was read once in its life, so a file an older version could not read kept that answer after an update
-- that can read it. read_version says which version of the readers and import settings read the file last (null: before
-- this file existed); when it is not today's, the uploads page has the file read again once (imports/reread.py).
-- #936: contents lists the files of a mixed zip by name with what each was used for, for the uploads list. File names
-- and codes only, never a value from a file.
-- Forward-only and additive: two nullable columns, which app_rw may set as it sets the upload's status.

alter table imports.uploads
    add column read_version varchar(64),
    add column contents jsonb;
grant update (read_version, contents) on imports.uploads to app_rw;
