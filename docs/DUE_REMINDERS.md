# Due-date reminder emails (issue #616, D-143)

Kartaa emails each owner of a business before a GST return is due, and once when it becomes overdue, so a business
that does not open Kartaa before the 11th or the 20th still hears about it.

## What is sent, and when

Once a day at 09:00 IST (EventBridge schedule `due-reminders`, worker task `due_reminders`), for each active owner of
each active business that has a GSTIN and a filing frequency:

| Kind | When | Subject (example) |
| --- | --- | --- |
| soon | a return is due in 3 days or fewer (`SOON_DAYS`) | GSTR-1 for Nov 2026 is due in 3 days |
| overdue | a return is 1 to 7 days past its due date (`OVERDUE_DAYS`) | GSTR-3B for Oct 2026 is overdue |

A return counts when "Your GST filing" would list it as not done: not filed, not skipped and (an IFF) not marked
submitted, over this quarter and the three before it. Returns and due dates come from the same rules as the client view
(`filing/client_status.py`, D-106, D-135), so a refdata extension moves the reminder too.

Each owner gets at most one email per return and kind: `filing.due_reminders` keeps a row per (business, owner, GSTIN,
form, period, kind), written in the transaction that queues the email. A second run the same day, or the next day,
sends nothing more. A return more than 7 days late never starts a reminder, so switching the feature on does not mail
a backlog. Owners only: admins, billing users and accountants get nothing.

The email (template `return_due`) names the business, the return, the period and the due date, links to
`/b/<business>/filing`, says that marking a return filed outside Kartaa stops its reminders, and links to the owner's
own on/off setting.

## Turning them off (issue #622)

Each owner can turn the emails off, and back on, for themselves: Settings > Email reminders
(`/b/<business>/settings/reminders`, `PUT /api/v1/me/due-reminders` with `{"on": false}`). One setting per person,
for every business they own; other owners keep theirs. It is stored as `identity.users.due_reminders_off` (additive
migration 202612090900, default false, so everyone starts with reminders on), and `GET /me` returns it as
`user.due_reminders`. The task skips an owner who turned it off before claiming anything, so turning it back on later
still sends a reminder they have not had yet. Each change is a user-level audit row (`auth.due_reminders_off` /
`auth.due_reminders_on`); saying the same thing twice writes nothing. The Settings link and page show only while
`filing.due_reminders.enabled` is on (`features.due_reminders` in `GET /me/businesses`), and only to owners.

## Switches

- Refdata `filing.due_reminders.enabled`, shipped `"false"`. While false the task reads nothing and sends nothing.
  Turn it on with a later-dated row once Pankaj approves.
- The EventBridge schedule `due-reminders` also ships disabled, like `purge` and `retention`. Turning the feature on is one
  change: a later refdata row with value "true" and `enabled = true` on the schedule in `infra/modules/stack/main.tf`.
- Mail goes the way every Kartaa email goes: the worker queues it, the mailer Lambda sends it through SES. No new
  provider. Real sending needs SES production access (Pankaj's pre-deploy list).

## Security

The one read across businesses is `identity.auth_due_reminder_owners()` (security definer, owned by `identity_auth`):
active owner IDs and business IDs only, never a name or an email. Everything else runs in that business's own unit of
work, as that owner, under row-level security; the owner's email is read through `users_self`. Logs carry IDs and counts
only.

## Try it in the demo

    ./demo.sh                      # start the demo, then in a second terminal:
    ./demo.sh reminders 2026-12-08 # switch on, and run the task as if today were 8 December 2026
    ./demo.sh codes                # the emails are printed here in full

The demo business must have a filing frequency (Settings > Company > GST filing) for any return to be due.

## Not built

- Reminders by WhatsApp or SMS (would need a paid provider and Pankaj's approval).
- A reminder for a return with no due date (quarterly GSTR-3B for state 97).
- If the mail queue refuses a message after the database commit, that one email is lost (the same as every other
  Kartaa email, `send_after_commit`); the row stays, so it is not retried.
