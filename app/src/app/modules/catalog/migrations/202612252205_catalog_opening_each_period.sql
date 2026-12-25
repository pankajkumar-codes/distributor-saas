-- #800: stock tracking is a setting, and turning it on starts afresh from opening stock, so opening stock is once per
-- product each time stock is turned on. Additive only: the once-ever index from #797 stays, so an opening after stock
-- was turned on again is an adjustment marked with a reason (inventory.REOPENING). Both kinds of opening row carry the
-- stock_since they were entered under, and this index allows one per product per period. Other rows leave it null.
alter table catalog.stock_movements
    add column opening_period timestamptz;

create unique index stock_movements_opening_period_uq
    on catalog.stock_movements (business_id, product_id, opening_period)
    where opening_period is not null;
