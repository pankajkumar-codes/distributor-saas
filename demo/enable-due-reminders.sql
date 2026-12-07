-- Demo only, and only from `./demo.sh reminders` (or `.\demo.ps1 reminders`): turn on the due-date reminder emails
-- (#616, D-143) in the demo's own throwaway database, so Pankaj can read them before approving them anywhere else.
-- Never run this against any other database: there `filing.due_reminders.enabled` stays off until Pankaj approves it.
-- A new refdata.loads row makes the running API reload.
update refdata.values set value = 'true' where key = 'filing.due_reminders.enabled';
insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)
values (gen_random_uuid(), 'demo-due-reminders', '{}', 0, 0, 1);
