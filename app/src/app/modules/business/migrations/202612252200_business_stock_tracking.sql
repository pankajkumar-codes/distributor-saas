-- #800: stock tracking is a setting, off for every business, old and new, including businesses with stock entries
-- already recorded (Pankaj, 2026-12-25). Null means off; otherwise the time it was last turned on. Stock entries
-- made before that time stay in catalog.stock_movements (insert-only) but no longer count. Additive and nullable:
-- RLS and grants on business.profiles stay as they are. A change goes through PATCH /profile (stock_tracking).
alter table business.profiles
    add column stock_since timestamptz;
