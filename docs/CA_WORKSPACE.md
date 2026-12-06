# Client workspace for accountants (CA multi-client view)

Status: built behind a switch that is **off** (D-135). Owner asked for it on 2026-12-06 (feature 3 of the
December feature research); the CEO settled the open choices below.

## Problem

An accountant (CA, tax practitioner or bookkeeper) looks after many small businesses. Each business already
invites them with the **CA** role (Settings > Your team), and they can switch between businesses one at a
time from "Your businesses". To see who is late they must open every business. Nothing shows, on one
screen, which clients have a return overdue or due this week.

## What the person gets

A page **Clients** (`/clients`) that lists every business the person can see returns for, with:

| Column | What it shows |
|---|---|
| Business | Display name, GSTIN in figures below it |
| Your role | Owner, Admin or CA |
| Filing | Monthly, Quarterly, or "Not set" |
| Next due | The earliest return not yet filed whose due date is today or later: return name, period, date (`GSTR-3B · Nov 2026 · 20-12-2026`). "—" when nothing is due |
| Overdue | How many returns are past their due date and not filed. "—" when none |
| Status | One chip: **Overdue** (red), **Due in N days** (amber, 0 to 7 days), **On track** (green), **Set up needed** (grey: no GSTIN or no filing frequency yet) |
| Open | Goes into that business at Your GST filing (`/b/{id}/filing`), with the person's own role there; for Set up needed, its Home, whose checklist says what is missing |

Above the table: a search box (business name or GSTIN, filters as you type) and four tabs with counts:
All, Overdue, Due this week, Set up needed. Rows sort by status (overdue first, then the soonest due date,
then name). Six rows per page, so the page fits one laptop screen (rule UI-1). On a phone (and so in the
Android app) each row becomes a card, the same as every other table in the app.

The page title is **Clients** when the person holds the CA role anywhere; otherwise **All businesses**
(an owner with several businesses gets the same view of their own businesses).

### Where it is reached

- "Your businesses" gets a button **Open client view** at the top.
- In a business, the sidebar's business block gets a link **All clients** (or **All businesses**) under the
  business name.
- Both appear only while the switch is on and the person can see returns in two or more businesses, or
  holds the CA role in at least one.

## Rules

1. **Who is listed.** Every business where the person is an **active member** and their role has
   `returns.view` (owner, admin, CA). Billing members don't see returns, so those businesses are left out.
   A support user (who has no memberships) gets an empty list. Pending invitations are not listed; the
   person accepts them from the invitation link as today.
2. **Which returns count.** The returns of the last four quarters (this one included) whose period has
   started, with the business's filing frequency for each quarter (the same returns "Your GST filing" lists:
   GSTR-1 and GSTR-3B monthly, or IFF, PMT-06, GSTR-1 and GSTR-3B for a quarterly filer). A quarter before
   any frequency was chosen has none.
3. **Due dates** come from the GST due-dates module as it stands today (refdata rows, state-wise quarterly
   GSTR-3B, government extensions; D-106). Nothing is invented. A return with no due date (a quarterly
   GSTR-3B for a state in neither group) is never counted overdue and shows "check the portal".
4. **Done** means filed and locked, skipped, or (an IFF only) marked submitted on the portal. An unlocked
   return counts as not done.
5. **Overdue** = not done and the due date is before today (India time). **Due this week** = not done and due
   today or within the next 7 days.
6. **Read only.** The page never creates or changes any business data (the only write is the session's last-activity
   time, as on every screen), not even the return rows "Your GST filing"
   creates on first visit; a return that has no row yet is worked out from the frequency and due-date rules.
   Opening a business uses its normal screens and the person's role there.
7. **One client failing never blanks the page.** If one business cannot be worked out (for example a missing
   due-date row), it shows the status **Couldn't load** (logged with the request ID) and the others show as usual.
   The role is checked again for each business: someone moved to Billing since the list was read sees nothing of it.
8. **Limits.** At most `workspace.clients.max` businesses (refdata, 200). Past that the page says the list is
   cut and to use search in "Your businesses".

## Tenant isolation (security)

- `GET /api/v1/me/clients` checks, **for each business separately**, the caller's session and active
  membership with the same database function every `/b/{business_id}` route uses
  (`identity.auth_resolve`), in its own transaction bound to that business only. Each of those transactions
  is read only and runs as `app_ro`, so row-level security limits it to that one business and no write is
  possible.
- A business whose check fails (membership deactivated a moment ago, business gone) is left out; nothing of
  it is returned. A session that is no longer valid fails the whole request with 401.
- The role's `returns.view` permission is checked from the permissions matrix for each business.
- The business IDs come from the caller's own memberships on the server, never from the request.
- The answer carries only names, GSTINs, roles, frequencies, return names, periods, due dates and statuses.

## The switch

- Refdata key `workspace.clients.enabled` (boolean, default **false**).
- While off: `GET /me/clients` answers 404 like an unknown route, `GET /me/businesses` says
  `features.client_workspace: false`, the entry points are hidden and `/clients` shows the not-found page.
- **Demo:** `./demo.sh --ca-workspace` (Windows: `.\demo.ps1 -CaWorkspace`) turns it on in the demo's own
  database and adds a made-up accountant, `ca@example.com` (same password as the demo account), invited as CA
  to Demo Traders and two more made-up businesses.
- **Production:** turned on by a new refdata row (`value: "true"` with a later `valid_from`) in a PR, after the
  owner has tested it.

## Not in this slice

- Bulk actions (reminders to all clients, export all JSON at once), a CA firm with several staff sharing one
  client list, client-side notes, fees and billing for the CA.
- A CA inviting a client (today the business invites the CA).
- Mail or WhatsApp reminders of due dates (feature 8 of the research).

## Acceptance criteria

1. Switch off: `/me/clients` is 404, `features.client_workspace` is false, no entry point shows.
2. Switch on: a CA member of three businesses sees all three with the right next due return and overdue count.
3. A business where the person is only Billing, a deactivated membership, and a business they were never
   invited to never appear, and no field of theirs is in the answer.
4. Statuses follow rules 4 and 5, including a filed return, a skipped one, an unlocked one and a submitted IFF.
5. The request writes nothing (no return rows created; the per-business transactions are read only).
6. "Open" goes to that business's Your GST filing; the person's own role applies there.
7. Search and tabs filter; six rows a page; desktop fits one screen at 1366x696; phone shows cards at 390 px.
