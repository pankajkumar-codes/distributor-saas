-- The team metrics dashboards (D-196) count what customers do from the activity log: which day, which business,
-- which kind of action. Only these columns, never the data, target or reason. Readable by identity_auth only while
-- the bound caller is a company account whose role covers customer numbers.
grant usage on schema platform to identity_auth;
grant select (business_id, user_id, support_grant_id, action, at) on platform.audit_log to identity_auth;
create policy staff_metrics on platform.audit_log for select to identity_auth
    using (identity.auth_staff_may('numbers'));
