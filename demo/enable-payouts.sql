-- Demo only, and only when you start it with `./demo.sh --payouts` (or `.\demo.ps1 -Payouts`): turn on reading
-- marketplace payment files (#647) in the demo's own throwaway database, so it can be tested before Pankaj turns it on
-- anywhere else. Never run this against any other database: there the switch stays off until a later-dated refdata
-- row turns it on. A new refdata.loads row makes the running API reload.
update refdata.values set value = 'true' where key = 'payouts.enabled';
insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)
values (gen_random_uuid(), 'demo-payouts', '{}', 0, 0, 1);
