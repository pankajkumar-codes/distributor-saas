-- The team metrics dashboards (D-196): the business's display name for the customer lists, and which marketplaces it
-- sells on for the "Sells on" filter. identity.auth_metrics_rows reads them; the policies of 202612261210 still let
-- identity_auth read only while the bound caller is a company account whose role covers customer numbers.
grant select (trade_name, legal_name) on business.profiles to identity_auth;
grant select (marketplace) on business.marketplace_channels to identity_auth;
