-- Demo only, and only when you start it with `./demo.sh --payments` (or `.\demo.ps1 -Payments`): turn on payments
-- received, money owed, WhatsApp reminders and the UPI QR (#599, D-137) in the demo's own throwaway database, so
-- Pankaj can test them before approving them anywhere else. Never run this against any other database, and never copy
-- it into staging or production config: there `payments.enabled` stays off until Pankaj approves it. A new
-- refdata.loads row makes the running API reload.
update refdata.values set value = 'true' where key = 'payments.enabled';
insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)
values (gen_random_uuid(), 'demo-payments', '{}', 0, 0, 1);
