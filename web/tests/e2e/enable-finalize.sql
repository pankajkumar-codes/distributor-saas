-- Test setup only (the web-e2e job and a local run): turn the finalize switch on, and lift the per-address code caps, as the backend tests do, so the R2
-- happy path can issue a practice invoice. A new refdata.loads row makes the running API rebuild its refdata snapshot.
-- Production changed this by a dated refdata row from 2026-12-14 (D-154, #690), so both updates below are a no-op from that date.
update refdata.values set value = 'true' where key = 'sales.finalize.enabled';
-- Live numbering may then be turned on by a business owner in Settings > Invoice numbering, as in the demo (D-121), so the
-- live-documents spec can follow a live invoice and its notes into GSTR-1. Every other spec's business stays in practice
-- mode, because practice is each business's own default until its owner turns live numbers on.
update refdata.values set value = 'true' where key = 'sales.finalize.live';
-- Every spec signs up a fresh account from one address, so the per-address hourly caps on codes (20) would be spent
-- by the suite itself as specs are added. Raised here only; the product values are unchanged.
update refdata.values set value = '1000' where key in ('auth.code_requests_per_ip_per_hour', 'auth.code_checks_per_ip_per_hour');
-- The same for a page load's session refresh: the specs that open every screen spend the hourly cap in a few runs.
update refdata.values set value = '100000' where key = 'auth.refresh_per_ip_per_hour';
insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)
values (gen_random_uuid(), 'e2e', '{}', 0, 0, 2);
