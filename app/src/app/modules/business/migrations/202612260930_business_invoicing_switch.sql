-- #814, D-186: whether the business makes invoices in Kartaa. On for every business, old and new, until an owner or admin
-- turns it off (Pankaj, 2026-12-26). While off, sales refuses new invoices, notes and cancellations; what was issued
-- stays, downloads and still counts in returns, and numbering carries on where it was when it is turned on again.
-- Additive with a constant default: RLS and grants on business.profiles stay as they are. A change goes through
-- PATCH /profile, which bumps the version and writes the audit row like any other profile field.
alter table business.profiles
    add column invoicing_enabled boolean not null default true;
