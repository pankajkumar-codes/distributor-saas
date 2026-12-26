-- What the internal Customers page counts (D-187): which businesses have said where they sell. identity_auth owns the one
-- function that reads this (identity.auth_staff_customers, next file). It gets three columns and nothing else: no
-- name, GSTIN, address or figure. The policies let it read only while the bound caller is a company account whose
-- role covers customer numbers, so no other identity function can use the right by mistake.
grant usage on schema business to identity_auth;
grant select (business_id, marketplaces_answered_at) on business.profiles to identity_auth;
grant select (business_id, enabled) on business.marketplace_channels to identity_auth;
create policy staff_counts on business.profiles for select to identity_auth
    using (identity.auth_staff_may('numbers'));
create policy staff_counts on business.marketplace_channels for select to identity_auth
    using (identity.auth_staff_may('numbers'));
