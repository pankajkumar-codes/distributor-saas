-- #949: where in the zip each file was, so a file left out is listed on the page of the marketplace whose folder it came
-- from, and a folder the seller named "Non-GST" is remembered. Used only for files that are not read into the returns.
-- Forward-only and additive: one nullable column (null for a zip sorted before this file existed).

alter table imports.bundle_files add column folder varchar(255);
