-- Demo only, and only when you start it with `./demo.sh --ca-workspace` (or `.\demo.ps1 -CaWorkspace`): turn on the
-- client view for accountants (docs/CA_WORKSPACE.md, issue #598, D-134) in the demo's own throwaway database. Never run
-- this against any other database, and never copy it into production config: there the switch stays off until Pankaj
-- turns it on with a refdata row. A new refdata.loads row makes the running API reload.
update refdata.values set value = 'true' where key = 'workspace.clients.enabled';
insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)
values (gen_random_uuid(), 'demo-ca-workspace', '{}', 0, 0, 1);
