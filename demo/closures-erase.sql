-- Local demo only (./demo.sh closures erase): every business that is closing reaches its erase date now, so the daily
-- task erases it (issue #699 part 3). Irreversible in this throwaway database. Never run this anywhere else.
update identity.closure_requests set erase_after = now() - interval '1 minute'
where undone_at is null and erased_at is null;
