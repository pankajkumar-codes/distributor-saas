-- Demo only, and only when you start it with `./demo.sh --logo` (or `.\demo.ps1 -Logo`): turn on the optional invoice
-- logo (#613, D-140) in the demo's own throwaway database, so Settings > Invoice logo appears and a logo uploaded there
-- prints on documents finalized afterwards. Never run this against any other database, and never copy it into staging
-- or production config: there the switch stays off until Pankaj turns it on with a refdata row. A new refdata.loads row
-- makes the running API reload.
update refdata.values set value = 'true' where key = 'invoice.logo.enabled';
insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)
values (gen_random_uuid(), 'demo-logo', '{}', 0, 0, 1);
