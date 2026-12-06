-- #595, D-133: the supplier's name as the AI bill reader read it from a photo or scan, offered on the review screen for
-- the business to check before it confirms. At most 120 characters, as the confirmed supplier_name; null from the text
-- reader and for a blank draft. Forward-only and additive: no existing row changes, and the table stays insert-only
-- (its triggers and grants cover the new column).
alter table imports.purchase_drafts
    add column supplier_name varchar(120) check (supplier_name is null or supplier_name <> '');
