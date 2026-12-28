-- #868: a buyer that is an SEZ unit or developer, or that receives deemed exports. Kartaa can't invoice either yet (a
-- supply to an SEZ is inter-state and zero-rated, IGST Act s.7(5)(b) and s.16; deemed exports go in GSTR-1 Table 6C), so
-- the business marks such a buyer and invoices to them are stopped instead of being filed as ordinary B2B. Additive:
-- every existing customer is a regular buyer.
alter table catalog.customers
    add column buyer_kind text not null default 'regular'
        constraint customers_buyer_kind_check check (buyer_kind in ('regular', 'sez', 'deemed_export'));
