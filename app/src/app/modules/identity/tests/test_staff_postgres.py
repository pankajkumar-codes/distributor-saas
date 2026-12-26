"""The company's own area (D-187) on PostgreSQL as app_rw, with the fake provider and FakeMailer: who can get in, from
which address, and what each role opens. Skipped unless PG_ADMIN_URL points at a disposable server."""

import uuid

import pytest
from sqlalchemy import exc, text

from platform_common.auth import set_local_verifier
from platform_common.fake_auth import CLIENT_ID, ISSUER
from platform_common.mail_templates import SUPPORT_EMAIL

from .auth_env import ORIGIN, PASSWORD, auth_env, end_sessions, one, sign_up, verify
from .conftest import PG_ADMIN_URL
from .test_support_totp_postgres import BUSINESS

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")

TEAM = {"origin": "http://localhost:5174"}
API = "/api/v1"
OWNER = "admin@company.example"
ASHA = "asha@example.com"  # a customer who owns a business
ROUTES = {  # area -> a read route in it
    "support": "/support/grants",
    "numbers": "/staff/customers",
    "emails": "/staff/customers/emails",
    "team": "/staff/team",
}
AREAS = {
    "owner": {"support", "numbers", "emails", "team"},
    "support": {"support"},
    "marketing": {"numbers", "emails"},
    "product": {"numbers"},
}


def first_owner(admin, email=OWNER):
    with admin.begin() as c:
        c.execute(text("set local role identity_auth"))
        c.execute(text("select identity.staff_invite_first_owner(:i, :e, 7)"), {"i": uuid.uuid4(), "e": email})


def bearer(r):
    return {"authorization": f"Bearer {r.json()['access_token']}"}


def key(headers):
    return {**headers, "idempotency-key": str(uuid.uuid4())}


def ask_code(client, email, headers):
    return client.post(f"{API}/auth/signup", json={"email": email, "password": PASSWORD}, headers=headers)


def code_for(mail, email):
    return next((p["code"] for t, a, p in reversed(mail.sent) if t in ("signup_code", "team_setup_code") and a == email), None)


def two_step(client, idp, me):
    secret = client.post(f"{API}/me/totp/setup", headers=me).json()["secret"]
    assert client.post(f"{API}/me/totp/confirm", json={"code": idp.totp_code(secret)}, headers=me).status_code == 204
    return secret


def join(client, idp, mail, email, *, totp=True):
    assert ask_code(client, email, TEAM).status_code == 202
    r = verify(client, code_for(mail, email), email=email, headers=TEAM)
    assert r.status_code == 200, r.text
    me = bearer(r)
    if totp:
        two_step(client, idp, me)
    return me


@pytest.fixture()
def env():
    with auth_env() as (client, idp, mail, admin):
        set_local_verifier(idp.jwks(), issuer=ISSUER, client_id=CLIENT_ID)
        asha = bearer(verify(client, sign_up(client, mail, ASHA).params["code"], email=ASHA))
        made = client.post(f"{API}/b", json=BUSINESS, headers={**asha, "idempotency-key": "k1"})
        assert made.status_code == 201, made.text
        first_owner(admin)
        owner = join(client, idp, mail, OWNER)
        yield client, idp, mail, admin, asha, owner, made.json()["business_id"]
        set_local_verifier(None)


def invite(client, owner, email, role):
    return client.post(f"{API}/staff/team/invites", json={"email": email, "role": role}, headers=owner)


def hire(env, role, email=None):
    client, idp, mail, _, _, owner, _ = env
    email = email or f"{role}@company.example"
    assert invite(client, owner, email, role).status_code == 201
    return join(client, idp, mail, email)


# --- What each role opens ----------------------------------------------------------


@pytest.mark.parametrize("role", list(AREAS))
def test_each_role_opens_its_own_areas_and_nothing_else(env, role):
    client, *_, owner, _ = env
    me = owner if role == "owner" else hire(env, role)
    for area, path in ROUTES.items():
        assert client.get(API + path, headers=me).status_code == (200 if area in AREAS[role] else 404), (role, area)
    about = client.get(f"{API}/staff/me", headers=me).json()
    assert (about["role"], about["two_step_on"], set(about["areas"])) == (role, True, AREAS[role])


def test_a_customer_gets_404_everywhere(env):
    client, _, _, _, asha, _, _ = env
    for path in (*ROUTES.values(), "/staff/me"):
        assert client.get(API + path, headers=asha).status_code == 404, path
    assert invite(client, asha, "x@company.example", "owner").status_code == 404
    for method, path in (("DELETE", "invites"), ("DELETE", "people"), ("PATCH", "people")):
        body = {"json": {"role": "owner"}} if method == "PATCH" else {}
        assert client.request(method, f"{API}/staff/team/{path}/{uuid.uuid4()}", headers=asha, **body).status_code == 404


def test_only_the_owner_manages_the_team(env):
    client = env[0]
    for role in ("support", "marketing", "product"):
        me = hire(env, role)
        assert invite(client, me, "new@company.example", "owner").status_code == 404, role
        assert client.get(f"{API}/staff/team", headers=me).status_code == 404


def test_nothing_opens_before_two_step_sign_in_is_on(env):
    client, idp, mail, _, _, owner, _ = env
    assert invite(client, owner, "second@company.example", "owner").status_code == 201
    me = join(client, idp, mail, "second@company.example", totp=False)
    for path in ROUTES.values():
        assert client.get(API + path, headers=me).status_code == 404, path
    about = client.get(f"{API}/staff/me", headers=me).json()
    assert (about["two_step_on"], about["areas"]) == (False, [])


def test_only_support_roles_can_use_a_customers_grant(env):
    client, _, _, _, asha, owner, bid = env
    support, marketing = hire(env, "support"), hire(env, "marketing")
    page = f"{API}/b/{bid}/profile"
    assert client.get(page, headers=support).status_code == 404  # nobody gave access yet
    assert client.post(f"{API}/b/{bid}/support-grants", json={"sections": ["customers"]}, headers=asha).status_code == 201
    assert client.get(page, headers=support).status_code == 200
    assert client.get(page, headers=owner).status_code == 200
    assert client.get(page, headers=marketing).status_code == 404
    assert client.patch(page, json={}, headers=support).status_code in (403, 404)


# --- Which address signs whom in -----------------------------------------------------


def test_each_address_signs_in_its_own_kind_of_account_only(env):
    client, idp, mail, admin, _, owner, _ = env
    end_sessions(admin)
    ask = lambda email, at: client.post(f"{API}/auth/signin", json={"email": email, "password": PASSWORD}, headers=at)  # noqa: E731
    wrong = client.post(f"{API}/auth/signin", json={"email": ASHA, "password": "Wrong-Horse-42!"}, headers=ORIGIN).json()
    crossed = ask(ASHA, TEAM)
    assert (crossed.status_code, crossed.json()) == (401, wrong)
    assert "set-cookie" not in crossed.headers
    assert ask(ASHA, ORIGIN).status_code == 200

    secret = idp.user(OWNER).totp_secret
    crossed = ask(OWNER, ORIGIN)  # refused before the app's code is asked for
    assert (crossed.status_code, crossed.json()) == (401, wrong)
    for at, status in ((ORIGIN, 401), (TEAM, 200)):  # nor does a challenge from the team address work here
        challenge = ask(OWNER, TEAM).json()["challenge"]
        r = client.post(f"{API}/auth/signin/totp",
                        json={"email": OWNER, "challenge": challenge, "code": idp.totp_code(secret)}, headers=at)
        assert r.status_code == status, r.text
    assert "__Secure-rt-team=" in r.headers["set-cookie"]


def test_a_cookie_of_one_site_is_no_session_on_the_other(env):
    client, idp, mail, admin, *_ = env
    asha_refresh = idp.initiate_auth(ASHA, PASSWORD).refresh_token
    # Asha's refresh token under the team's cookie name, from the team's address: refused.
    r = client.post(f"{API}/auth/refresh", headers={**TEAM, "cookie": f"__Secure-rt-team={asha_refresh}"})
    assert r.status_code == 401
    assert "__Secure-rt-team=" in r.headers["set-cookie"] and "__Secure-rt=" not in r.headers["set-cookie"]


def test_refresh_keeps_working_on_the_right_site(env):
    client, idp, mail, admin, *_ = env
    end_sessions(admin)
    client.cookies.clear()
    r = client.post(f"{API}/auth/signin", json={"email": ASHA, "password": PASSWORD}, headers=ORIGIN)
    token = r.headers["set-cookie"].split("__Secure-rt=")[1].split(";")[0]
    ok = client.post(f"{API}/auth/refresh", headers={**ORIGIN, "cookie": f"__Secure-rt={token}"})
    assert ok.status_code == 200, ok.text


# --- Sign-up: invited emails only, and a company email never becomes a customer --------------


def test_the_team_address_has_no_open_sign_up(env):
    client, _, mail, admin, *_ = env
    before = len(mail.sent)
    stranger = ask_code(client, "stranger@example.com", TEAM)
    known = ask_code(client, ASHA, TEAM)
    assert (stranger.status_code, stranger.json()) == (known.status_code, known.json()) == (202, stranger.json())
    assert len(mail.sent) == before
    # A code asked for on the site doesn't open the team address.
    ask_code(client, "stranger@example.com", ORIGIN)
    r = verify(client, code_for(mail, "stranger@example.com"), email="stranger@example.com", headers=TEAM)
    assert (r.status_code, r.json()["error"]["code"]) == (400, "code_not_accepted")
    assert one(admin, "select count(*) from identity.users where email = 'stranger@example.com'") == 0


def test_an_invited_email_cant_sign_up_as_a_customer(env):
    client, _, mail, admin, _, owner, _ = env
    assert invite(client, owner, "hire@company.example", "support").status_code == 201
    before = len(mail.sent)
    r = ask_code(client, "hire@company.example", ORIGIN)
    assert r.status_code == 202 and len(mail.sent) == before
    ask_code(client, "hire@company.example", TEAM)
    r = verify(client, code_for(mail, "hire@company.example"), email="hire@company.example", headers=ORIGIN)
    assert r.status_code == 400
    assert one(admin, "select count(*) from identity.users where email = 'hire@company.example'") == 0


def test_a_cancelled_or_expired_invitation_no_longer_works(env):
    client, _, mail, admin, _, owner, _ = env
    for end in ("cancel", "expire"):
        email = f"{end}@company.example"
        iid = invite(client, owner, email, "support").json()["id"]
        ask_code(client, email, TEAM)
        if end == "cancel":
            assert client.delete(f"{API}/staff/team/invites/{iid}", headers=owner).status_code == 204
            assert client.delete(f"{API}/staff/team/invites/{iid}", headers=owner).status_code == 404
        else:
            with admin.begin() as c:
                c.execute(text("update identity.staff_invites set created_at = now() - interval '9 days',"
                               " expires_at = now() - interval '1 day' where id = :i"), {"i": iid})
        assert verify(client, code_for(mail, email), email=email, headers=TEAM).status_code == 400


def test_a_customers_email_cant_be_invited_to_the_team(env):
    client, _, mail, _, asha, owner, bid = env
    r = invite(client, owner, " ASHA@example.com ", "support")
    assert (r.status_code, r.json()["error"]["code"], r.json()["error"]["field"]) == (409, "already_customer", "email")
    assert "already enrolled as a customer" in r.json()["error"]["message"]
    # Someone a customer has invited into their business counts too, before they have a login.
    asked = client.post(f"{API}/b/{bid}/invitations", json={"email": "ca@firm.example", "role": "ca"}, headers=key(asha))
    assert asked.status_code == 201, asked.text
    assert invite(client, owner, "ca@firm.example", "support").json()["error"]["code"] == "already_customer"
    assert invite(client, owner, OWNER, "support").json()["error"]["code"] == "already_on_team"
    assert not [t for t, *_ in mail.sent if t == "staff_invite"]


def test_a_customer_who_signed_up_after_the_invitation_cant_join(env):
    client, _, mail, admin, _, owner, _ = env
    email = "late@example.com"
    sign_up(client, mail, email)  # their sign-up on the site was already under way
    customer_code = code_for(mail, email)
    invite(client, owner, email, "support")
    assert verify(client, customer_code, email=email).status_code == 400  # now a company email
    with admin.begin() as c:  # and if the login came to exist anyway, the team address refuses it
        c.execute(text("insert into identity.users (id, cognito_sub, email) values (gen_random_uuid(), 's-late', :e)"), {"e": email})
    ask_code(client, email, TEAM)
    assert verify(client, "000000", email=email, headers=TEAM).status_code == 400
    assert one(admin, "select staff_role from identity.users where email = :e", e=email) is None


def test_a_customer_cant_add_a_company_email_and_isnt_told_why(env):
    client, _, _, _, asha, owner, bid = env
    invite(client, owner, "hire@company.example", "support")
    for email in (OWNER, "hire@company.example"):
        r = client.post(f"{API}/b/{bid}/invitations", json={"email": email, "role": "ca"}, headers=key(asha))
        assert (r.status_code, r.json()["error"]["code"]) == (422, "email_not_allowed")
        assert not {"team", "staff", "kartaa"} & set(r.json()["error"]["message"].lower().split())


@pytest.mark.parametrize("role", ["owner", "support", "marketing", "product"])
def test_the_database_keeps_every_role_out_of_businesses(env, role):
    client, _, _, admin, _, _, bid = env
    uid = one(admin, "select id from identity.users where email = :e", e=OWNER)
    with admin.begin() as c:
        c.execute(text("update identity.users set staff_role = :r where id = :u"), {"r": role, "u": uid})
    with pytest.raises(exc.DBAPIError, match="company account"), admin.begin() as c:
        c.execute(text("insert into identity.memberships (id, business_id, user_id, role)"
                       " values (gen_random_uuid(), :b, :u, 'ca')"), {"b": bid, "u": uid})
    with pytest.raises(exc.DBAPIError, match="member of a business"), admin.begin() as c:
        c.execute(text("update identity.users set staff_role = :r where email = :e"), {"r": role, "e": ASHA})


# --- The team page -----------------------------------------------------------------------


def test_a_hire_is_added_by_email_and_role(env):
    client, idp, mail, admin, _, owner, _ = env
    r = invite(client, owner, "Sam@Company.example", "support")
    assert r.status_code == 201 and r.json()["email"] == "sam@company.example"
    sent = mail.last("staff_invite", "sam@company.example")
    assert sent == {"role_label": "Support", "days": "7", "team": "http://localhost:5174"}
    waiting = client.get(f"{API}/staff/team", headers=owner).json()["people"][-1]
    assert (waiting["joined"], waiting["role"], waiting["invite_expired"]) == (False, "support", False)
    # Added again with another role: the new one counts.
    assert invite(client, owner, "sam@company.example", "product").status_code == 201
    sam = join(client, idp, mail, "sam@company.example")
    assert client.get(f"{API}/staff/me", headers=sam).json()["role"] == "product"
    people = client.get(f"{API}/staff/team", headers=owner).json()["people"]
    assert [(p["email"], p["joined"], p["role"], p["two_step_on"], p["me"]) for p in people] == [
        (OWNER, True, "owner", True, True), ("sam@company.example", True, "product", True, False)]
    assert one(admin, "select count(*) from platform.audit_log where action = 'staff.invited'") == 2


def test_a_role_change_counts_on_the_next_request(env):
    client, _, _, admin, _, owner, _ = env
    me = hire(env, "product")
    uid = client.get(f"{API}/me", headers=me).json()["user"]["id"]
    assert client.patch(f"{API}/staff/team/people/{uid}", json={"role": "support"}, headers=owner).status_code == 204
    assert client.get(API + ROUTES["support"], headers=me).status_code == 200
    assert client.get(API + ROUTES["numbers"], headers=me).status_code == 404
    assert client.patch(f"{API}/staff/team/people/{uid}", json={"role": "boss"}, headers=owner).status_code == 422
    assert one(admin, "select data::text from platform.audit_log where action = 'staff.role_changed'")


def test_removing_someone_ends_their_access_at_once_and_frees_the_email(env):
    client, idp, mail, admin, _, owner, _ = env
    me = hire(env, "support", "sam@company.example")
    uid = client.get(f"{API}/me", headers=me).json()["user"]["id"]
    assert client.delete(f"{API}/staff/team/people/{uid}", headers=owner).status_code == 204
    assert client.get(f"{API}/me", headers=me).status_code == 401
    assert client.post(f"{API}/auth/signin", json={"email": "sam@company.example", "password": PASSWORD},
                       headers=TEAM).status_code == 401
    assert client.delete(f"{API}/staff/team/people/{uid}", headers=owner).status_code == 404
    again = hire(env, "marketing", "sam@company.example")
    assert client.get(f"{API}/staff/me", headers=again).json()["role"] == "marketing"


def test_the_owner_cant_change_or_remove_themselves(env):
    client, *_, owner, _ = env
    uid = client.get(f"{API}/me", headers=owner).json()["user"]["id"]
    assert client.patch(f"{API}/staff/team/people/{uid}", json={"role": "product"}, headers=owner).status_code == 404
    assert client.delete(f"{API}/staff/team/people/{uid}", headers=owner).status_code == 404


def test_a_customer_cant_be_reached_through_the_team_routes(env):
    client, _, _, admin, asha, owner, _ = env
    uid = client.get(f"{API}/me", headers=asha).json()["user"]["id"]
    assert client.patch(f"{API}/staff/team/people/{uid}", json={"role": "support"}, headers=owner).status_code == 404
    assert client.delete(f"{API}/staff/team/people/{uid}", headers=owner).status_code == 404
    assert client.get(f"{API}/me", headers=asha).status_code == 200


# --- Customers ---------------------------------------------------------------------------


def test_customer_numbers_count_customers_only(env):
    client, _, mail, admin, asha, owner, bid = env
    verify(client, sign_up(client, mail, "new@example.com").params["code"], email="new@example.com")
    r = client.get(f"{API}/staff/customers", headers=owner).json()
    assert (r["people"], r["owners"], r["businesses"]) == (2, 1, 1)
    kinds = {k["kind"]: (k["businesses"], k["people"]) for k in r["kinds"]}
    assert kinds == {"invoices": (0, 0), "gst": (0, 0), "both": (0, 0), "not_set_up": (1, 1), "no_business": (0, 1)}
    assert [m["businesses"] for m in r["new_businesses"]] == [1]
    with admin.begin() as c:
        c.execute(text("update business.profiles set marketplaces_answered_at = now() where business_id = :b"), {"b": bid})
    kinds = {k["kind"]: k["businesses"] for k in client.get(f"{API}/staff/customers", headers=owner).json()["kinds"]}
    assert (kinds["invoices"], kinds["both"], kinds["not_set_up"]) == (1, 0, 0)
    with admin.begin() as c:
        c.execute(text("insert into business.marketplace_channels (business_id, marketplace, enabled, changed_by)"
                       " select :b, 'amazon', true, id from identity.users where email = :e"
                       " on conflict (business_id, marketplace) do update set enabled = true"), {"b": bid, "e": ASHA})
    kinds = {k["kind"]: k["businesses"] for k in client.get(f"{API}/staff/customers", headers=owner).json()["kinds"]}
    assert (kinds["invoices"], kinds["both"]) == (0, 1)
    with admin.begin() as c:  # invoicing turned off (D-186): GST returns only, and no longer in the other groups
        c.execute(text("update business.profiles set invoicing_enabled = false where business_id = :b"), {"b": bid})
    kinds = {k["kind"]: k["businesses"] for k in client.get(f"{API}/staff/customers", headers=owner).json()["kinds"]}
    assert (kinds["gst"], kinds["invoices"], kinds["both"], kinds["not_set_up"]) == (1, 0, 0, 0)
    assert client.get(f"{API}/staff/customers/emails?kind=gst", headers=owner).json()["emails"] == [ASHA]


def test_email_lists_are_for_owner_and_marketing_and_opening_one_is_recorded(env):
    client, _, _, admin, *_ = env
    marketing, product = hire(env, "marketing"), hire(env, "product")
    r = client.get(f"{API}/staff/customers/emails", headers=marketing)
    assert r.json() == {"kind": None, "emails": [ASHA]} and r.headers["cache-control"] == "no-store"
    assert client.get(f"{API}/staff/customers/emails?kind=both", headers=marketing).json()["emails"] == []
    assert client.get(f"{API}/staff/customers/emails?kind=nope", headers=marketing).status_code == 422
    assert client.get(f"{API}/staff/customers", headers=product).json()["can_see_emails"] is False
    row = one(admin, "select data::text from platform.audit_log where action = 'staff.emails_viewed' order by at limit 1")
    assert "all" in row and "@" not in row


def test_the_database_gives_product_no_emails_and_support_no_rows(env):
    """The function itself, so a route that forgot its check would still leak nothing."""
    client, _, _, admin, *_ = env
    for role, rows in (("product", 1), ("support", 0)):
        hire(env, role)
        with admin.begin() as c:
            u = c.execute(text("select id, cognito_sub from identity.users where email = :e"), {"e": f"{role}@company.example"}).one()
            c.execute(text("set local role app_rw"))
            c.execute(text("select set_config('app.user_id', :i, true), set_config('app.user_sub', :s, true)"),
                      {"i": str(u.id), "s": u.cognito_sub})
            got = c.execute(text("select email from identity.auth_staff_customers()")).scalars().all()
        assert got == [None] * rows, role


def test_the_application_cant_add_an_owner_or_read_invitations(env):
    admin = env[3]
    for sql in ("select identity.staff_invite_first_owner(gen_random_uuid(), 'x@y.zz', 7)",
                "select * from identity.staff_invites",
                "update identity.users set staff_role = 'owner'"):
        with pytest.raises(exc.DBAPIError, match="permission denied"), admin.begin() as c:
            c.execute(text("set local role app_rw"))
            c.execute(text(sql))


# --- The support fixes ----------------------------------------------------------------------


def test_giving_access_emails_support_and_the_list_says_who_and_why(env):
    client, _, mail, _, asha, owner, bid = env
    given = client.post(f"{API}/b/{bid}/support-grants", json={"reason": "Invoice PDF looks wrong", "sections": ["invoices"]}, headers=asha)
    assert given.status_code == 201
    sent = mail.last("support_access_given", SUPPORT_EMAIL)
    assert (sent["business_name"], sent["given_by"], sent["reason"]) == ("Vashi Essentials", ASHA, "Invoice PDF looks wrong")
    [g] = client.get(f"{API}/support/grants", headers=owner).json()["grants"]
    assert (g["business_name"], g["given_by"], g["reason"]) == ("Vashi Essentials", ASHA, "Invoice PDF looks wrong")
    assert g["given_at"] and g["expires_at"] == given.json()["expires_at"]


# --- Emails to a company account (#830) --------------------------------------------


def reset(client, email, at):
    return client.post(f"{API}/auth/reset", json={"email": email}, headers=at)


def test_a_company_account_gets_the_team_version_of_every_account_email(env):
    client, idp, mail, _, _, owner, _ = env
    site = {"team": TEAM["origin"]}
    assert [(t, set(p)) for t, a, p in mail.sent if a == OWNER and t != "demo_totp_code"] == [
        ("team_setup_code", {"code", "minutes", "team"}), ("team_totp_on", {"team"})]
    assert client.delete(f"{API}/me/totp", headers=owner).status_code == 204
    assert mail.last("team_totp_off", OWNER) == site
    r = client.post(f"{API}/me/password", json={"current_password": PASSWORD, "new_password": "Another-Horse-77!"}, headers=owner)
    assert r.status_code == 204, r.text
    assert mail.last("team_password_changed", OWNER) == site
    assert all(t.startswith("team_") for t, a, _ in mail.sent if a == OWNER and t != "demo_totp_code")


@pytest.mark.parametrize("asked_at", [TEAM, ORIGIN], ids=["team site", "customers' site"])
def test_a_company_account_resets_its_password_and_signs_in_on_the_team_site(env, asked_at):
    client, idp, mail, _, _, _, _ = env
    new = "Another-Horse-77!"
    assert reset(client, OWNER, asked_at).status_code == 202
    sent = mail.last("team_reset_code", OWNER)
    assert sent["team"] == TEAM["origin"]
    done = client.post(f"{API}/auth/reset/verify", json={"email": OWNER, "code": sent["code"], "new_password": new}, headers=asked_at)
    assert done.status_code == 200, done.text
    assert mail.last("team_password_changed", OWNER) == {"team": TEAM["origin"]}
    sign_in = lambda at: client.post(f"{API}/auth/signin", json={"email": OWNER, "password": new}, headers=at)  # noqa: E731
    on_team = sign_in(TEAM)
    assert on_team.status_code == 200 and "access_token" not in on_team.json()  # two-step sign-in is still asked for
    assert sign_in(ORIGIN).status_code == 401  # why the emailed links must open the team site


def test_a_reset_before_the_setup_points_an_invited_person_to_the_setup_page(env):
    client, _, mail, _, _, owner, _ = env
    assert invite(client, owner, "sam@company.example", "support").status_code == 201
    sam, nobody = reset(client, "sam@company.example", TEAM), reset(client, "nobody@example.com", TEAM)
    assert (sam.status_code, sam.json()) == (nobody.status_code, nobody.json())  # the page doesn't say who is invited
    assert mail.last("team_reset_not_set_up", "sam@company.example") == {"team": TEAM["origin"]}
    assert mail.last("reset_no_account", "nobody@example.com") == {}


def test_a_customer_never_gets_a_team_email_even_when_it_asks_on_the_team_site(env):
    client, _, mail, _, _, _, _ = env
    assert reset(client, ASHA, TEAM).status_code == 202
    code = mail.last("reset_code", ASHA)["code"]
    r = client.post(f"{API}/auth/reset/verify", json={"email": ASHA, "code": code, "new_password": "Another-Horse-77!"}, headers=TEAM)
    assert r.status_code == 200
    assert mail.last("password_changed", ASHA) == {}
    assert not [t for t, a, p in mail.sent if a == ASHA and (t.startswith("team_") or "team" in p)]
