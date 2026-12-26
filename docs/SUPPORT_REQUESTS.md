# Support requests inside Kartaa (#812, D-189)

Asked for by Pankaj on 2026-12-26: customers raise a request to us inside Kartaa, not only by email. They pick one of
the top problems from a short list, see the Help answers we already have for it, and only then write the request.
The list starts small and is rebuilt as we learn what customers ask about. Works the same on a phone, a laptop and in
the Android app (the same web build).

## The customer's side

| Where | What |
|---|---|
| Help page, Contact support (and the page's own menu) | **Get help with a problem** and **Your support requests**. Not shown to support staff viewing a business under a grant, or on the signed-out `/help`. The email address stays as well. |
| `/b/{id}/help/requests/new` | 1. Pick what it is about (the category list). 2. The matching Help answers, with **I still need help** and **That answered it**. A category with no answers goes straight to 3. 3. "In a few words" (150 characters) and "What were you trying to do, and what did you see?" (4,000), with the warning never to send passwords, two-step codes or the GST portal login. |
| `/b/{id}/help/requests` | The business's requests, latest activity first, each with its status: **Waiting for Kartaa support** (open), **Kartaa support replied** (answered), **Solved** (closed). |
| `/b/{id}/help/requests/{rid}` | Every message, a box to add one, and **Mark as solved**. A solved request shows a full-width **Solved** banner at the top with **Reopen** right beside the word, and the message box and Send are greyed out until it is reopened; Reopen (`POST .../{rid}/reopen`) turns the box back on and puts the cursor in it (#844). Writing on an answered request keeps it open. The team's request page shows the same banner and greyed reply box. |

Who sees what: owners and admins see every request of the business; billing and CA members see the ones they
raised. Everyone with a membership can raise one (permission `support.request`, allowed while a business is closing).

## The category list

`web/src/screens/help/supportCategories.ts` is the one place to change it (`section` names the part of the business to suggest when the owner gives support access from a request, D-195): add, rename, reorder or drop a category and
ship the web app. Each has a `code` (stored with every request, so we can count them), the `label` the customer sees
(the server keeps the label as shown, so a rename never rewrites old requests), a one-line `hint`, and the Help answer
ids to show first. A unit test checks that every answer id exists and every code is one the server takes
(`^[a-z][a-z_]{1,39}$`). Keep a code once it has been used, so counts stay comparable.

First list (2026-12-26), for Pankaj to change: creating or sending an invoice; uploading a report or invoices;
purchase bills or GSTR-2B; my GST return or its file; uploading the file on the GST portal; something failed or showed
an error; signing in or two-step codes; my account, team or data; something else, or an idea.

## The internal team's side

`/api/v1/support/requests` (list, with `status` and a keyset cursor `before_at` + `before_id`), `GET .../{id}`,
`POST .../{id}/messages` (`message_id` chosen by the caller, so a retry adds one message; status becomes answered and
the person who raised it gets the `support_request_answered` email with a link to the request) and
`POST .../{id}/status`. Anyone who is not a support account with two-step sign-in on gets the same 404 as an unknown
route (`support_requests.require_staff`, which asks `identity.auth_support_caller()`). The screens are in the
internal team area (team.kartaa.co.in, D-187), not in the customer app; nothing in the customer app mentions or links
to it.

| Where (team area, D-188, `web/src/team/RequestsPage.tsx`) | What |
|---|---|
| `/requests` | Every business's requests, latest activity first. Starts with **Needs a reply** (open); **Replied** (answered), **Solved** (closed) and **All** are filters. 50 at a time, then **Show more**. |
| `/requests/{rid}` | The business, who raised it, the problem type, every message, a reply box, **Mark as solved** and **Open again**. |

Owner and support roles only. Both pages ask the server again every minute while on screen.

## Emails

Each new request and each customer message also emails support@kartaa.co.in (`support_request_new_support`,
`support_request_reply_support`, with the business name, the requester's email, the subject and the message), so
nothing waits on the team area. The mailbox is at Zoho Mail, in its India data centre (OQ-SR-1). The request is saved and
shows in the app whatever happens to the email, because mail goes out after the commit and a failed send never undoes
it.

## Data

Tables `identity.support_requests` and `identity.support_request_messages`, scoped to the business by row-level
security; a support grant's read-only view sees none of them. The app role may insert only customer messages written
as the signed-in person, and may change only a request's status columns; the subject and messages can't be edited or
deleted. Team replies go through definer functions owned by `identity_auth`. Limits: 10 new requests and 50 messages per
person a day (409 `too_many_requests`, `too_many_messages`).

- **Download all your data**: `support/requests.csv`, one row per message (docs/ACCOUNT_CLOSURE.md).
- **Closing a business**: the requests and messages are erased with everything else on day 30
  (`identity.erase_closed_business`, migration `202612261010`).
- **Delete my login**: the requests stay with the business; the person's name and email go with the login.
- Audit rows: each reply and status change by the team writes one on the staff member's own log (who, which request, what
  changed; never the text), `staff.request_replied` and `staff.request_status_changed` (D-188). The customer's side writes
  none: a request is not a financial or stock record.
- Privacy page sections 2, 3 and 7 say this (docs/LEGAL_PAGES.md).

## Not built

Attachments (screenshots), a request without a business (before sign-up: the email address on the signed-out Help
page), and counts by category for the team (the team area can read `category` from the list).
