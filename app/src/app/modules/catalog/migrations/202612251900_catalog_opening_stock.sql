-- Opening stock (#797, backlog E3-2): what a business already held when it started using Kartaa, entered by hand. One
-- positive movement of its own kind, at most once per product (later corrections are adjustments), with no source
-- document and an optional unit cost. Additive: the kind and shape checks gain the new value, every existing row still
-- passes, and a new partial unique index keeps it to one per product.
alter table catalog.stock_movements drop constraint stock_movements_kind_check;
alter table catalog.stock_movements add constraint stock_movements_kind_check
    check (kind in ('purchase_in', 'sale_out', 'adjustment', 'reversal', 'return_in', 'written_off', 'opening'));
alter table catalog.stock_movements drop constraint stock_movements_check;
alter table catalog.stock_movements add constraint stock_movements_check
    check ((kind = 'purchase_in' and quantity > 0 and source_type = 'purchase_invoice'
                and source_id is not null and source_line_id is not null and reverses_id is null)
        or (kind = 'sale_out' and quantity < 0 and source_type in ('sales_invoice', 'sales_debit_note')
                and source_id is not null and source_line_id is not null and reverses_id is null)
        or (kind = 'adjustment' and source_id is null and source_line_id is null and reverses_id is null
                and btrim(coalesce(reason, '')) <> '')
        or (kind = 'reversal' and source_id is null and source_line_id is null and reverses_id is not null
                and btrim(coalesce(reason, '')) <> '')
        or (kind = 'return_in' and quantity > 0 and source_type = 'sales_credit_note'
                and source_id is not null and source_line_id is not null and reverses_id is null)
        or (kind = 'written_off' and quantity < 0 and source_type = 'credit_note_write_off'
                and source_id is not null and source_line_id is not null and reverses_id is null)
        or (kind = 'opening' and quantity > 0 and source_type is null and source_id is null
                and source_line_id is null and reverses_id is null));
-- One opening entry per product, ever: a wrong one is corrected by an adjustment, not a second opening.
create unique index stock_movements_opening_uq on catalog.stock_movements (business_id, product_id)
    where kind = 'opening';
