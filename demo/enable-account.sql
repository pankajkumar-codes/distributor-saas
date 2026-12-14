-- Demo only, and only when you start it with `./demo.sh --account` (or `.\demo.ps1 -Account`): turn on Settings ›
-- Your data and Close this business (#699, D-156, D-157) in the demo's own throwaway database, so Pankaj can test it before approving it anywhere
-- else. Never run this against any other database: there `account.data_export.enabled` stays off until Pankaj
-- approves it. A new refdata.loads row makes the running API reload.
update refdata.values set value = 'true' where key in ('account.data_export.enabled', 'account.closure.enabled');
insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)
values (gen_random_uuid(), 'demo-account', '{}', 0, 0, 1);
