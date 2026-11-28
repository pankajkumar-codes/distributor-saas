-- #489 (D-122): an IFF month can be marked "submitted on the portal, not filed yet". The GST CA's answer (OQ-IFF-2,
-- rule 59(2) and (3), IFF FAQ Q3, Q5, Q23 to Q25): an IFF submitted before its due date can still be filed later and
-- must be, so its documents stay out of the quarterly GSTR-1 and the quarter is not exported until the IFF is filed.
--
-- The mark is an event, not a status: the instance stays `open` (so marking it filed works as before) and the latest of
-- `submitted` and `submission_cleared` for the instance says whether it is submitted. `submission_cleared` takes back a
-- mark made by mistake, with a reason. Events stay insert-only (L5-2). Additive: the kind check gains two values, one
-- nullable column is added, and no existing row changes.
alter table filing.instance_events drop constraint instance_events_kind_check;
alter table filing.instance_events
    add constraint instance_events_kind_check check (kind in ('filed', 'paid', 'unlocked', 'skipped', 'unskipped',
        'superseded', 'due_date_changed', 'submitted', 'submission_cleared'));
alter table filing.instance_events add column submitted_on date;
alter table filing.instance_events
    add constraint instance_events_submitted_on check ((kind = 'submitted') = (submitted_on is not null));
