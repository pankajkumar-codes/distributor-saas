-- Demo only, and only when you start it with `./demo.sh --gstr2b` (or `.\demo.ps1 -Gstr2b`): turn on GSTR-2B matching
-- (#597) in the demo's own throwaway database, so it can be tested before Pankaj turns it on anywhere else. Never run
-- this against any other database: there the switch stays off until a later-dated refdata row turns it on.
-- A new refdata.loads row makes the running API reload.
update refdata.values set value = 'true' where key = 'purchases.gstr2b.enabled';
insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)
values (gen_random_uuid(), 'demo-gstr2b', '{}', 0, 0, 1);
