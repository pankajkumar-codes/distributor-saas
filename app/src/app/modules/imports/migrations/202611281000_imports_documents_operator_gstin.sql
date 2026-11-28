-- Marketplace documents, slice D2 (D-127, issue #544): the e-commerce operator's GSTIN on a confirmed document, for
-- the Type E rows of a marketplace sale (the return build fills it in a later slice). Forward-only and additive:
-- one nullable column, no backfill, nothing existing is read differently or altered. Existing rows stay null.
alter table imports.documents add column operator_gstin char(15)
    check (operator_gstin is null or operator_gstin ~ '^[0-9]{2}[A-Z0-9]{13}$');
