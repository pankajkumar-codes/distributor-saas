-- The team metrics dashboards (D-194) count invoices: how many a business issued, and when its first one was. Only
-- these three columns, never an amount, customer, product or number. Readable by identity_auth only while the bound
-- caller is a company account whose role covers customer numbers.
grant usage on schema sales to identity_auth;
grant select (business_id, kind, finalized_at) on sales.documents to identity_auth;
create policy staff_metrics on sales.documents for select to identity_auth
    using (identity.auth_staff_may('numbers'));
