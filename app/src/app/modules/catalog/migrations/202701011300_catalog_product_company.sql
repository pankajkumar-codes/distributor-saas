-- The company (brand) a product belongs to, such as the manufacturer whose goods a distributor stocks, so the
-- Products list can be filtered to one company and its stock downloaded for that company's super stockist. Optional
-- and typed by the business (or given in the product file): never taken from a supplier's name, since a super
-- stockist bills under its own. Additive and nullable: no backfill, no row rewritten.
alter table catalog.products
    add column company varchar(100) check (company = btrim(company) and company <> '');
comment on column catalog.products.company is
    'Optional company (brand) of the product, as the business names it; null when not set.';
create index products_company on catalog.products (business_id, lower(company)) where company is not null;
