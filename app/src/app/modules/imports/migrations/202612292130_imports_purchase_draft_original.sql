-- #965: a supplier credit or debit note read from its PDF keeps the original invoice number it prints, so the check
-- screen fills it in and nothing the file says is typed by hand. Forward-only: one nullable column; no row changes.

alter table imports.purchase_drafts
    add column original_number text check (char_length(original_number) between 1 and 40);
