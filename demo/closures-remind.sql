-- Local demo only (./demo.sh closures remind): every business that is closing is 6 days from its erase date, so the
-- daily task sends the 7-day reminder now (issue #699 part 3). Never run this anywhere else.
update identity.closure_requests set erase_after = now() + interval '6 days', reminded_at = null
where undone_at is null and erased_at is null;
