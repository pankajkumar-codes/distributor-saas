-- Demo only, and only when you start it with `./demo.sh --signature` (or `.\demo.ps1 -Signature`): turn on the optional
-- invoice signature (#601, D-138) in the demo's own throwaway database, so Settings > Invoice signature appears and a
-- signature drawn or uploaded there prints on documents finalized afterwards. Never run this against any other database,
-- and never copy it into staging or production config: there the switch stays off until Pankaj turns it on with a
-- refdata row. A new refdata.loads row makes the running API reload.
update refdata.values set value = 'true' where key = 'invoice.signature.enabled';
insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)
values (gen_random_uuid(), 'demo-signature', '{}', 0, 0, 1);
