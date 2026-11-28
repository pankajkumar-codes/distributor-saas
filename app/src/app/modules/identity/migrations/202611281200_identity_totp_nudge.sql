-- "Not now" on the Home prompt to turn on two-step sign-in (security audit item 10).
--
-- Two-step sign-in stays optional (TD-4a). Home asks owners and CAs to turn it on; this column
-- records when the person last said "Not now", so the prompt stays away on every device until
-- the web app's snooze ends. Nullable and additive: existing users simply see the prompt.
alter table identity.users add column totp_nudge_dismissed_at timestamptz;

-- app_rw may set only this column, and users_self_update keeps it to the caller's own row.
grant update (totp_nudge_dismissed_at) on identity.users to app_rw;
