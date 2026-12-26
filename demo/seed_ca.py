"""Local demo only, and only with `./demo.sh --ca-workspace` (or `.\\demo.ps1 -CaWorkspace`): a made-up accountant
for the client view (docs/CA_WORKSPACE.md, D-135).

    python demo/seed_ca.py http://api:8000        # inside the demo containers, after demo/seed.py

Adds two more made-up businesses owned by the demo account (Mehta Textiles, monthly; Sen Handlooms, no filing
frequency yet, so it shows "Set up needed"), then invites ca@example.com as CA to all three businesses and accepts
the invitations through the same API and mail file a person would use. Safe to run again: it keeps what exists.
Everything here is fictitious, with synthetic GSTINs.
"""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from seed import EMAIL, OUTBOX, PASSWORD, TERMS_VERSION, call, code_for, need, quarter_start, today_ist  # noqa: E402

CA_EMAIL = "ca@example.com"
EXTRA = [  # (trade name, synthetic GSTIN with a valid check character, filing frequency or None)
    ("Mehta Textiles", "19DEMOB1234B1Z2", "monthly"),
    ("Sen Handlooms", "19DEMOC1234C1ZZ", None),
]


def signin_or_signup(base, email):
    status, body = call(base, "POST", "/auth/signin", {"email": email, "password": PASSWORD})
    if status == 200 and "step" not in body:
        return body["access_token"]
    need(*call(base, "POST", "/auth/signup", {"email": email, "password": PASSWORD}), (202,), f"sign-up {email}")
    status, body = call(base, "POST", "/auth/signup/verify",
                        {"email": email, "code": code_for(email), "password": PASSWORD, "terms_version": TERMS_VERSION})
    return need(status, body, (200,), f"verify {email}")["access_token"]


def invite_links():
    """The invitation links mailed to the accountant so far, oldest first, from the local mail file."""
    if not OUTBOX.exists():
        return []
    mails = [json.loads(line) for line in OUTBOX.read_text().splitlines() if line.strip()]
    return [m["params"]["link"] for m in mails if m["to"] == CA_EMAIL and m["template"] == "invitation"]


def next_link(before):
    """The token of the first invitation link mailed after `before` links (mail is written just after the commit)."""
    for _ in range(60):
        links = invite_links()
        if len(links) > before:
            return links[before].rsplit("/", 1)[-1]
        time.sleep(0.5)
    raise SystemExit("seed_ca: no invitation mail arrived in the local mail file")


def main(base):
    owner = signin_or_signup(base, EMAIL)
    try:
        mine = {b["display_name"]: b["business_id"] for b in need(*call(base, "GET", "/me/businesses", None, owner), (200,), "list")["businesses"]}
        for name, gstin, frequency in EXTRA:
            if name in mine:
                continue
            bid = need(*call(base, "POST", "/b", {
                "registration": {"kind": "gstin", "gstin": gstin},
                "legal_name": f"{name} (made up)",
                "trade_name": name,
                "address": {"line1": "2 Demo Lane", "city": "Kolkata", "pin": "700001", "state_code": "19"},
                "turnover_band": "up_to_threshold",
                "einvoice_history": "no",
            }, owner), (201,), f"create {name}")["business_id"]
            if frequency:
                need(*call(base, "POST", f"/b/{bid}/filing-profile/frequency",
                           {"frequency": frequency, "effective_from": quarter_start(today_ist()).isoformat()}, owner),
                     (200, 201), f"frequency of {name}")
            mine[name] = bid
        pending = []
        for name, bid in mine.items():
            before = len(invite_links())
            status, body = call(base, "POST", f"/b/{bid}/invitations", {"email": CA_EMAIL, "role": "ca"}, owner)
            if status == 201:
                pending.append((name, next_link(before)))
            elif not (status == 409 or (status == 422 and body["error"]["code"] == "already_member")):
                need(status, body, (201,), f"invite to {name}")  # 409 or already_member: invited before
    finally:
        call(base, "POST", "/auth/signout", None, owner)  # one active session per user
    ca = signin_or_signup(base, CA_EMAIL)
    try:
        for name, token in pending:
            need(*call(base, "POST", f"/me/invitations/{token}/accept", None, ca), (200,), f"accept {name}")
    finally:
        call(base, "POST", "/auth/signout", None, ca)
    print(f"demo accountant {CA_EMAIL}: CA in {', '.join(sorted(mine))}")


if __name__ == "__main__":
    main(sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://localhost:8000")
