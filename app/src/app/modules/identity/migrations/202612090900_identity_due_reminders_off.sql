-- "Email me before a GST return is due" on or off, per person (issue #622, after #616 / D-143).
--
-- The daily due-date reminder task skips an owner who turned it off. One setting per person, for every business
-- they own. Not null with a default, and additive: everyone already signed up keeps getting reminders (once the
-- feature itself is switched on).
alter table identity.users add column due_reminders_off boolean not null default false;

-- app_rw may set only this column, and users_self_update keeps it to the caller's own row.
grant update (due_reminders_off) on identity.users to app_rw;
