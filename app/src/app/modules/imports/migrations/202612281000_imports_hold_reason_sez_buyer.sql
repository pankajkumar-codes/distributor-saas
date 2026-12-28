-- #868: one more reason an uploaded sale is held: its buyer GSTIN belongs to a customer the business marked as an SEZ
-- unit or developer or a buyer of deemed exports (`sez_buyer`, 9 characters, fits the existing varchar(20)). Such a sale
-- belongs in GSTR-1 Table 6B or 6C, which Kartaa does not build yet, so it is held out of the return instead of being
-- filed as ordinary B2B. Forward-only and additive: the check constraint is widened, no row changes.
alter table imports.import_rows drop constraint import_rows_hold_reason_check;
alter table imports.import_rows
    add constraint import_rows_hold_reason_check check (hold_reason in (
        'blank_hsn', 'blank_uqc', 'unknown_state', 'unknown_txn_type', 'blank_qty', 'sanity',
        'cashback_adjustment', 'price_adjustment', 'missing_original', 'number_format', 'pdf_unclear',
        'bill_ship_diff', 'sez_buyer'));
