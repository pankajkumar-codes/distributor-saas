-- #800: stock tracking is now a setting, and turning it on starts afresh from opening stock. Opening stock is once per
-- product each time stock is turned on, so the once-ever index from #797 goes; inventory.set_opening checks it under a
-- lock on the product row. Movements stay insert-only; nothing is changed or removed.
drop index if exists catalog.stock_movements_opening_uq;
