-- One more column for the internal Customers page (D-187): whether the business makes invoices in Kartaa (D-186), so
-- "GST returns only" can be counted. The policy of 202612261210 decides when it may be read; nothing else changes.
grant select (invoicing_enabled) on business.profiles to identity_auth;
