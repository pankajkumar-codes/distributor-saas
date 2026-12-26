"""Mail templates and QueueMailer (HLD §7, D-040, #676). Nothing here can send mail."""

import json
import re
from pathlib import Path

import pytest

from platform_common.mail_templates import LOGO_PATH, SUPPORT_EMAIL, TEMPLATES, render, render_email
from platform_common.mailer import FakeMailer, QueueMailer
from platform_common.queue import FakeQueue

PARAMS = {
    "signup_code": {"code": "042424", "minutes": "10"},
    "reset_code": {"code": "042424", "minutes": "10"},
    "totp_recovery_code": {"code": "042424", "minutes": "10"},
    "demo_totp_code": {"code": "042424", "minutes": "10"},
    "invitation": {"business_name": "Vashi Essentials", "inviter_name": "Asha", "role_label": "Billing",
                   "link": "https://app.example.in/invite/t0ken"},
    "return_due": {"business_name": "Vashi Essentials", "form_name": "GSTR-1", "period_label": "Nov 2026",
                   "when": "due in 3 days", "due_line": "is due on 11-12-2026",
                   "link": "https://app.example.in/b/x/filing",
                   "settings_link": "https://app.example.in/b/x/settings/reminders"},
    "annual_files_delete": {"business_name": "Vashi Essentials", "fy": "FY 2026-27", "files": "12 files",
                            "delete_on": "30-01-2028", "link": "https://app.example.in/b/x/annual-returns/2026-27"},
    "closure_started": {"business_name": "Vashi Essentials", "erase_on": "13-01-2027",
                        "link": "https://app.example.in/b/x/settings/data"},
    "closure_undone": {"business_name": "Vashi Essentials", "link": "https://app.example.in/b/x"},
    "closure_requested_support": {"business_name": "Vashi Essentials", "gstin": "19AAPFU0939F1ZS",
                                  "owner_email": "asha@vashi.example.in", "phone": "+91 98300 00000", "call_me": "yes",
                                  "reasons": "Too expensive", "comment": "none", "offer": "not shown",
                                  "erase_on": "13-01-2027"},
    "closure_undone_support": {"business_name": "Vashi Essentials", "gstin": "19AAPFU0939F1ZS"},
    "closure_reminder": {"business_name": "Vashi Essentials", "erase_on": "13-01-2027",
                         "link": "https://app.example.in/b/x/settings/data"},
    "closure_erased": {"business_name": "Vashi Essentials"},
    "login_deleted": {},
    "closure_erased_support": {"business_name": "Vashi Essentials", "gstin": "19AAPFU0939F1ZS", "rows": "1234",
                               "files": "12"},
    "support_access_given": {"business_name": "Vashi Essentials", "sections": "Customers, Sales invoices", "given_by": "asha@vashi.example.in",
                             "until": "27-12-2026, 15:04", "reason": "The return looks wrong"},
    "staff_invite": {"role_label": "Marketing", "days": "7", "team": "https://team.example.in"},
    "team_setup_code": {"code": "042424", "minutes": "10", "team": "https://team.example.in"},
    "team_reset_code": {"code": "042424", "minutes": "10", "team": "https://team.example.in"},
    **{t: {"team": "https://team.example.in"}
       for t in ("team_reset_not_set_up", "team_password_changed", "team_totp_on", "team_totp_off")},
    # issue #812: support requests raised inside Kartaa
    "support_request_new_support": {"business_name": "Vashi Essentials", "requester_email": "asha@vashi.example.in",
                                    "category": "Creating or sending an invoice", "subject": "Finalise fails",
                                    "message": "The Finalise button shows an error.", "request_id": "0190-abc"},
    "support_request_reply_support": {"business_name": "Vashi Essentials", "requester_email": "asha@vashi.example.in",
                                      "subject": "Finalise fails", "message": "Still failing.",
                                      "request_id": "0190-abc"},
    "support_request_answered": {"subject": "Finalise fails", "business_name": "Vashi Essentials",
                                 "link": "https://app.example.in/b/x/help/requests/0190-abc"},
}
CODE_TEMPLATES = sorted(t for t, p in PARAMS.items() if "code" in p)


def _preheader(html: str) -> str:
    return re.search(r'<div style="display:none;[^"]*">(.*?)&#847;', html, re.S).group(1)


@pytest.fixture(autouse=True)
def _site(monkeypatch):
    monkeypatch.setenv("APP_ORIGIN", "https://www.kartaa.co.in/")


@pytest.mark.parametrize("template", sorted(TEMPLATES))
def test_every_template_renders_both_parts_and_keeps_codes_out_of_the_subject_and_preview(template):
    mail = render_email(template, PARAMS.get(template, {}))
    assert (mail.subject, mail.text) == render(template, PARAMS.get(template, {}))
    assert mail.subject and mail.text and mail.html.startswith("<!DOCTYPE html>")
    assert "$" not in mail.subject + mail.text + mail.html and "{origin}" not in mail.text + mail.html
    assert "042424" not in mail.subject and "042424" not in _preheader(mail.html)
    if template in CODE_TEMPLATES:
        assert "042424" in mail.text and "042424" in mail.html
        assert "valid for 10 minutes" in mail.text and "valid for 10 minutes" in mail.html
    # One shared layout: the logo from the site, the support address, no placeholder text (#658).
    assert f'src="https://www.kartaa.co.in{LOGO_PATH}"' in mail.html and 'alt="Kartaa"' in mail.html
    assert SUPPORT_EMAIL in mail.text and f"mailto:{SUPPORT_EMAIL}" in mail.html
    for marker in ("TODO", "TBD", "lorem", "placeholder", "example.com"):
        assert marker.lower() not in (mail.text + mail.html).lower()


TEAM_TEMPLATES = sorted(t for t, p in PARAMS.items() if "team" in p)


@pytest.mark.parametrize("template", TEAM_TEMPLATES)
def test_a_company_accounts_email_links_only_to_the_team_site(template):  # #830
    mail = render_email(template, PARAMS[template])
    links = set(re.findall(r'href="(https?://[^"]+)"', mail.html)) | set(re.findall(r"https?://\S+", mail.text))
    assert links and all(link.startswith("https://team.example.in") for link in links), links
    words = (mail.text + mail.html).lower()
    assert "team" in mail.subject.lower() and "kartaa team area" in mail.text.lower()
    for customers in ("sign-up", "small businesses", "create an account", "your profile"):
        assert customers not in words, customers


@pytest.mark.parametrize("template", sorted(TEMPLATES - set(TEAM_TEMPLATES)))
def test_no_other_email_names_the_team_site(template):  # D-187: no customer sees it
    mail = render_email(template, PARAMS.get(template, {}))
    words = (mail.subject + mail.text + mail.html).lower()
    assert "team." not in words.replace("your team.", "") and "team area" not in words and "team account" not in words


def test_a_code_mail_queued_before_the_expiry_param_still_renders():
    mail = render_email("signup_code", {"code": "042424"})
    assert "042424" in mail.html and "valid for a short time only" in mail.text


def test_links_point_at_the_site():
    assert "https://www.kartaa.co.in/reset" in render_email("password_changed", {}).html
    assert 'href="https://www.kartaa.co.in/signin"' in render_email("already_registered", {}).html
    due = render_email("return_due", PARAMS["return_due"])
    assert 'href="https://app.example.in/b/x/filing"' in due.html
    assert 'href="https://app.example.in/b/x/settings/reminders"' in due.html
    assert "Settings > Email reminders: https://app.example.in/b/x/settings/reminders" in due.text


@pytest.mark.parametrize(
    ("template", "params"),
    [("signup_code", {}), ("signup_code", {"code": "1", "extra": "x"}), ("password_changed", {"code": "1"}),
     ("reset_code", {"code": 42}), ("no_such_template", {}), ("password_changed", {"minutes": "10"})],
)
def test_missing_extra_or_non_string_params_are_refused(template, params):
    with pytest.raises(ValueError):
        render(template, params)
    with pytest.raises(ValueError):
        FakeMailer().send(template, "a@example.com", params)


def test_a_name_cannot_add_lines_or_markup_and_an_empty_business_name_reads_naturally():
    params = {**PARAMS["invitation"], "inviter_name": "Asha\r\nBcc: x@example.com", "business_name": ""}
    subject, body = render("invitation", params)
    assert subject == "Asha Bcc: x@example.com invited you to join their business on Kartaa"
    assert "\r" not in body and "Bcc: x@example.com invited" in body
    html = render_email("invitation", {**PARAMS["invitation"], "business_name": '<b>Evil</b> "Co"'}).html
    assert "<b>Evil</b>" not in html and "&lt;b&gt;Evil&lt;/b&gt; &quot;Co&quot;" in html


def test_the_support_address_is_the_one_the_site_shows():
    config = Path(__file__).resolve().parents[3] / "landing" / "site.config.json"
    assert json.loads(config.read_text(encoding="utf-8"))["support_contact"] == SUPPORT_EMAIL


def test_the_logo_file_the_emails_point_at_is_in_the_web_app():
    assert (Path(__file__).resolve().parents[3] / "web" / "public" / LOGO_PATH.lstrip("/")).is_file()


def test_queue_mailer_queues_the_message_for_the_mailer_lambda():
    queue = FakeQueue()
    QueueMailer(queue).send("signup_code", "a@example.com", {"code": "042424", "minutes": "10"})
    assert queue.sent == [{"template": "signup_code", "to": "a@example.com", "params": {"code": "042424", "minutes": "10"}}]
    with pytest.raises(ValueError):
        QueueMailer(queue).send("signup_code", "not-an-address", {"code": "1"})
    assert len(queue.sent) == 1
