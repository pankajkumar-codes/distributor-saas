"""The emails the mailer Lambda sends (LLD-1 §2 mailer/templates, #676).

Every email is written once as structured content (`_Email`) and rendered twice from the same words: a branded HTML
part (one shared layout, email-safe tables and inline styles) and a plain-text part for mail apps that show no HTML.
SES sends both as multipart/alternative.

Rules the templates keep:
- A code never appears in a subject line or the inbox preview line, which mail apps show in notifications and lists.
- Every parameter is a one-line string; in HTML it is escaped, so a business or person's name can't add markup.
- A company account (D-187) gets the team_ version of an account email, with links to the team site, which the API passes as
  "team". No customer email names that site (#830).
- Nothing visible is a placeholder (#658): the footer names only what exists (the support address, the site).

`render` is also the check every Mailer runs before a message leaves the request, so a missing, extra or non-string
parameter fails in tests rather than in the mailer.
"""

import html
import os
from dataclasses import dataclass, field
from string import Template

# The support address and the site. SUPPORT_EMAIL is the same value as `support_contact` in landing/site.config.json
# (a test checks they match).
SUPPORT_EMAIL = "support@kartaa.co.in"
DEFAULT_ORIGIN = "https://www.kartaa.co.in"
# Served from web/public/email/; versioned, because the site caches everything but index.html for a year.
LOGO_PATH = "/email/kartaa-logo-v1.png"
LOGO_WIDTH, LOGO_HEIGHT = 136, 32

# Brand tokens (web/src/styles.css, mocks v16).
_ACCENT, _ACCENT_SOFT, _INK, _MUTED, _FAINT = "#0f5f57", "#e8f3f1", "#111111", "#5b5b5b", "#767676"
_LINE, _PAGE = "#e3e3e3", "#f4f4f4"
_SANS = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
_MONO = "'SFMono-Regular',Menlo,Consolas,'Liberation Mono','Courier New',monospace"

_IGNORE = "If this wasn't you, you can ignore this email."
_SECURE = "If you didn't do this, reset your password now and contact support."
_TEAM_SECURE = f"If you didn't do this, reset your password now and write to {SUPPORT_EMAIL}."
_TEAM_SECURE_LINK = f"If you didn't do this, write to {SUPPORT_EMAIL} and reset your password now: $team/reset"
_TEAM_REASON = "You got this email because it's about your Kartaa team account."


@dataclass(frozen=True)
class _Email:
    subject: str
    preheader: str  # the grey line after the subject in an inbox list: never a code
    heading: str
    intro: tuple[str, ...]  # paragraphs before the code or button
    code: bool = False  # show $code large, with "valid for $minutes minutes"
    button: tuple[str, str] | None = None  # (label, url); the url may be "$link" or "{origin}/path"
    outro: tuple[str, ...] = ()  # paragraphs after the code or button
    note: str = _IGNORE  # the small line before the footer
    reason: str = "You got this email because someone used this address on Kartaa."
    defaults: dict[str, str] = field(default_factory=dict)  # for params that may be empty
    optional: frozenset[str] = frozenset()  # params an older queued message may lack
    team: bool = False  # to a company account: takes "team", the team site's address, for its links and footer


_CODE_OPTIONAL = frozenset({"minutes"})  # messages queued before #676 carry only "code"

_TEMPLATES: dict[str, _Email] = {
    "signup_code": _Email(
        subject="Your Kartaa sign-up code",
        preheader="Use this code to finish creating your Kartaa account.",
        heading="Confirm your email",
        intro=("Enter this code on the sign-up page to finish creating your Kartaa account.",),
        code=True,
        outro=("Don't share this code with anyone. Kartaa will never ask you for it by phone, chat or email.",),
        optional=_CODE_OPTIONAL,
    ),
    "already_registered": _Email(
        subject="You already have a Kartaa account",
        preheader="Sign in, or reset your password if you've forgotten it.",
        heading="You already have an account",
        intro=(
            "Someone, perhaps you, tried to sign up with this email address. You already have a Kartaa account,"
            " so there's nothing to create.",
        ),
        button=("Sign in to Kartaa", "{origin}/signin"),
        outro=("Forgotten your password? Reset it here: {origin}/reset",),
    ),
    "reset_code": _Email(
        subject="Your Kartaa password reset code",
        preheader="Use this code to choose a new password.",
        heading="Reset your password",
        intro=("Enter this code on the reset page to choose a new password.",),
        code=True,
        outro=("Don't share this code with anyone. Kartaa will never ask you for it by phone, chat or email.",),
        note=f"{_IGNORE} Your password hasn't changed.",
        optional=_CODE_OPTIONAL,
    ),
    "reset_no_account": _Email(
        subject="Kartaa password reset",
        preheader="No Kartaa account uses this email address.",
        heading="No account with this email",
        intro=(
            "Someone asked to reset the password for this email address, but no Kartaa account uses it."
            " If that was you, you may have signed up with a different address.",
        ),
        button=("Create an account", "{origin}/signup"),
    ),
    "password_changed": _Email(
        subject="Your Kartaa password was changed",
        preheader="You've been signed out everywhere else.",
        heading="Your password was changed",
        intro=("Your Kartaa password was just changed, and you've been signed out everywhere else.",),
        button=("Reset your password", "{origin}/reset"),
        note=_SECURE,
        reason="You got this email because it's about the security of your Kartaa account.",
    ),
    "totp_on": _Email(
        subject="Two-step sign-in is on",
        preheader="Your Kartaa account now asks for a code from your authenticator app.",
        heading="Two-step sign-in is on",
        intro=(
            "Two-step sign-in with an authenticator app is now on. Each time you sign in, Kartaa will ask for"
            " the code your app shows.",
        ),
        button=("Reset your password", "{origin}/reset"),
        note=_SECURE,
        reason="You got this email because it's about the security of your Kartaa account.",
    ),
    "totp_off": _Email(
        subject="Two-step sign-in is off",
        preheader="Your Kartaa account no longer asks for an authenticator code.",
        heading="Two-step sign-in is off",
        intro=("Two-step sign-in with an authenticator app is now off. You can turn it on again from your profile.",),
        button=("Reset your password", "{origin}/reset"),
        note=_SECURE,
        reason="You got this email because it's about the security of your Kartaa account.",
    ),
    # TOTP recovery by support (LLD-2 §6.3). The code goes only to the account's address; the
    # user reads it to support, never the other way round.
    "totp_recovery_code": _Email(
        subject="Your code for Kartaa support",
        preheader="Read this code to support only if you contacted them yourself.",
        heading="Your code for support",
        intro=("Kartaa support is helping you turn off two-step sign-in. Here is your code.",),
        code=True,
        outro=("Read it to the support person only if you contacted support yourself.",),
        note="If you didn't contact support, ignore this email: nothing changes without the code.",
        reason="You got this email because it's about the security of your Kartaa account.",
        optional=_CODE_OPTIONAL,
    ),
    "totp_off_by_support": _Email(
        subject="Support turned off two-step sign-in",
        preheader="Sign in with your password and turn it on again from your profile.",
        heading="Support turned off two-step sign-in",
        intro=(
            "Kartaa support removed two-step sign-in from your account, and you've been signed out everywhere."
            " Sign in with your password and turn it on again from your profile.",
        ),
        button=("Sign in to Kartaa", "{origin}/signin"),
        note=_SECURE,
        reason="You got this email because it's about the security of your Kartaa account.",
    ),
    # To the support address when a customer gives support access (D-187). "until" is India time.
    "support_access_given": _Email(
        subject="$business_name gave support access",
        preheader="Read-only access until $until (India time).",
        heading="$business_name gave support access",
        intro=(
            "$given_by gave Kartaa support read-only access to $business_name.",
            "What they shared: $sections",
            "It ends on $until (India time).",
            "What they need help with: $reason",
        ),
        note="Reply to the customer from this mailbox if you need more details.",
        reason="You got this email because this is Kartaa's support address.",
        defaults={"business_name": "A business", "reason": "they didn't say"},
    ),
    # To a hire the owner added (D-187). The link is the team address.
    "staff_invite": _Email(
        subject="Set up your Kartaa team account",
        preheader="You've been added to the Kartaa team as $role_label.",
        heading="You've been added to the Kartaa team",
        intro=(
            "You've been added as $role_label. Set up your account with this email address: choose a password, then turn"
            " on two-step sign-in with an authenticator app on your phone.",
        ),
        button=("Set up your account", "$team/setup"),
        outro=("The invitation works for $days days.",),
        note="If you weren't expecting this, you can ignore this email.",
        reason="You got this email because the owner of Kartaa added this address to the team.",
        team=True,
    ),
    # The account emails, for a company account (#830): identity/service/account_mail.py picks these.
    "team_setup_code": _Email(
        subject="Your Kartaa team setup code",
        preheader="Use this code to finish setting up your team account.",
        heading="Confirm your work email",
        intro=("Enter this code on the setup page to finish setting up your Kartaa team account.",),
        code=True,
        outro=("Don't share this code with anyone. Nobody at Kartaa will ask you for it.",),
        reason=_TEAM_REASON,
        optional=_CODE_OPTIONAL,
        team=True,
    ),
    "team_reset_code": _Email(
        subject="Your Kartaa team password reset code",
        preheader="Use this code to choose a new password for your team account.",
        heading="Reset your team password",
        intro=("Enter this code on the reset page to choose a new password for your Kartaa team account.",),
        code=True,
        outro=(
            "Don't share this code with anyone. Nobody at Kartaa will ask you for it.",
            "Then sign in here: $team/signin",
        ),
        note=f"{_IGNORE} Your password hasn't changed.",
        reason=_TEAM_REASON,
        optional=_CODE_OPTIONAL,
        team=True,
    ),
    "team_reset_not_set_up": _Email(
        subject="Set up your Kartaa team account first",
        preheader="There's no password to reset yet.",
        heading="Your team account isn't set up yet",
        intro=(
            "Someone, perhaps you, asked to reset the password for this email address. You've been added to the Kartaa"
            " team, but you haven't set up your account, so there's no password to reset.",
        ),
        button=("Set up your account", "$team/setup"),
        reason="You got this email because the owner of Kartaa added this address to the team.",
        team=True,
    ),
    "team_password_changed": _Email(
        subject="Your Kartaa team password was changed",
        preheader="You've been signed out everywhere else.",
        heading="Your team password was changed",
        intro=("The password of your Kartaa team account was just changed, and you've been signed out everywhere else.",),
        button=("Reset your password", "$team/reset"),
        note=_TEAM_SECURE,
        reason=_TEAM_REASON,
        team=True,
    ),
    "team_totp_on": _Email(
        subject="Two-step sign-in is on for your Kartaa team account",
        preheader="Signing in to the team area now asks for a code from your authenticator app.",
        heading="Two-step sign-in is on",
        intro=(
            "Two-step sign-in with an authenticator app is now on for your Kartaa team account. Each time you sign in to"
            " the team area, it will ask for the code your app shows.",
        ),
        button=("Open the team area", "$team"),
        note=_TEAM_SECURE_LINK,
        reason=_TEAM_REASON,
        team=True,
    ),
    "team_totp_off": _Email(
        subject="Two-step sign-in is off for your Kartaa team account",
        preheader="Turn it on again to use the team area.",
        heading="Two-step sign-in is off",
        intro=(
            "Two-step sign-in with an authenticator app is now off for your Kartaa team account. The team area needs it,"
            " so its pages stay closed to you until you turn it on again.",
        ),
        button=("Turn it on again", "$team/account/security"),
        note=_TEAM_SECURE_LINK,
        reason=_TEAM_REASON,
        team=True,
    ),
    # Local demo only (never sent in AWS: see identity/demo_hint.py). The fake provider's two-step code is not what an
    # authenticator app shows, so the demo prints it where the sign-up codes are printed.
    "demo_totp_code": _Email(
        subject="Local demo: your two-step code",
        preheader="Local demo only.",
        heading="Local demo: your two-step code",
        intro=("Local demo only. Enter this two-step code to sign in.",),
        code=True,
        note="This email is only sent by the local demo.",
        optional=_CODE_OPTIONAL,
    ),
    "invitation": _Email(
        subject="$inviter_name invited you to join $business_name on Kartaa",
        preheader="Accept the invitation to start working together on Kartaa.",
        heading="You're invited to $business_name",
        intro=("$inviter_name invited you to join $business_name on Kartaa as $role_label.",),
        button=("Accept the invitation", "$link"),
        note="If you weren't expecting this, you can ignore this email.",
        reason="You got this email because a Kartaa user invited this address.",
        defaults={"business_name": "their business"},
    ),
    # Due-date reminders (issue #616, D-143), to each owner of the business. "when": "due in 3 days", "due today",
    # "overdue"; "due_line": "is due on 11-12-2026" or "was due on ... and is not marked filed in Kartaa yet";
    # "settings_link": the owner's on/off setting (#622).
    "return_due": _Email(
        subject="$form_name for $period_label is $when",
        preheader="$business_name: $form_name for $period_label $due_line.",
        heading="$form_name for $period_label is $when",
        intro=("$business_name: $form_name for $period_label $due_line.", "See what is ready and get your files in Kartaa."),
        button=("Open your return", "$link"),
        outro=("Filed it outside Kartaa already? Mark it filed in Kartaa and the reminders stop for that return.",),
        note="To stop these emails, turn them off in Settings > Email reminders: $settings_link",
        reason="You got this email because you own $business_name in Kartaa.",
    ),
    # Uploaded files go after the annual return (issue #706, docs/ANNUAL_RETURN.md section 8), to each owner, a first
    # and a final warning. "fy": "FY 2026-27"; "files": "12 files"; "delete_on": 30-01-2028.
    "annual_files_delete": _Email(
        subject="Your uploaded files for $fy will be deleted on $delete_on",
        preheader="$business_name: download any file you still need before $delete_on, or ask Kartaa to keep them.",
        heading="Uploaded files for $fy will be deleted on $delete_on",
        intro=(
            "$business_name: the annual return (GSTR-9) for $fy is recorded in Kartaa. On $delete_on Kartaa deletes the "
            "$files that were uploaded in that year.",
            "Your invoices, your returns and the figures Kartaa read from those files stay. Only the uploaded files go.",
        ),
        button=("See the year or keep the files", "$link"),
        outro=(
            "Download any file you still need before then. GST law asks you to keep your records for 72 months, so "
            "keep your own copies.",
            "Want Kartaa to keep them for now? Open the year and choose Keep my files.",
        ),
        note="If the annual return was recorded by mistake, reopen it in Kartaa and nothing is deleted.",
        reason="You got this email because you own $business_name in Kartaa.",
    ),
    # Closing a business (issue #699, docs/ACCOUNT_CLOSURE.md). To the owner who closed it; "erase_on": 13-01-2027.
    "closure_started": _Email(
        subject="$business_name will be closed on Kartaa on $erase_on",
        preheader="You can download your data or undo this until $erase_on.",
        heading="$business_name is closing",
        intro=(
            "You asked to close $business_name on Kartaa. It is read only now: your team and share links no longer work.",
            "On $erase_on we erase its data for good. Until then you can sign in, download all your data, or undo the closing.",
        ),
        button=("Download your data or undo", "$link"),
        outro=("GST law asks you to keep your records for 72 months. Keep the file you downloaded somewhere safe.",),
        note="If you didn't ask for this, undo it now and reset your password.",
        reason="You got this email because you own $business_name in Kartaa.",
    ),
    "closure_undone": _Email(
        subject="$business_name is open again on Kartaa",
        preheader="Nothing will be erased. Your team can sign in again.",
        heading="$business_name is open again",
        intro=("The closing of $business_name was undone. Nothing will be erased, and your team can sign in again.",),
        button=("Open Kartaa", "$link"),
        note="If you didn't do this, contact support.",
        reason="You got this email because you own $business_name in Kartaa.",
    ),
    # To support@ for each closing, so the team can email or call during the window (Pankaj 2026-12-14). Every value
    # is one line; the comment is the owner's own words, flattened to one line.
    "closure_requested_support": _Email(
        subject="Closing: $business_name, erased on $erase_on",
        preheader="Owner $owner_email. Call me: $call_me.",
        heading="A business asked to close",
        intro=(
            "Business: $business_name ($gstin).",
            "Owner: $owner_email. Phone: $phone. Call me before deleting: $call_me.",
            "Why: $reasons.",
            "Comment: $comment",
            "Offer: $offer.",
            "Data is erased on $erase_on unless the owner undoes the closing.",
        ),
        note="Sent to Kartaa support only.",
        reason="You got this email because it is the Kartaa support address.",
    ),
    # Support requests raised inside Kartaa (#812). To support@ until the team's own screens are live, so none is
    # lost; they name no internal address. The message is the customer's own words, flattened to one line.
    "support_request_new_support": _Email(
        subject="Support request: $category from $business_name",
        preheader="$subject",
        heading="A new support request",
        intro=(
            "Business: $business_name.",
            "From: $requester_email.",
            "Problem: $category.",
            "Subject: $subject",
            "Message: $message",
            "Request ID: $request_id.",
        ),
        note="Sent to Kartaa support only. Reply to the customer from Kartaa so the reply shows in their app.",
        reason="You got this email because it is the Kartaa support address.",
    ),
    "support_request_reply_support": _Email(
        subject="Customer replied: $subject",
        preheader="$business_name added to their support request.",
        heading="A customer replied to a support request",
        intro=(
            "Business: $business_name.",
            "From: $requester_email.",
            "Subject: $subject",
            "Message: $message",
            "Request ID: $request_id.",
        ),
        note="Sent to Kartaa support only. Reply to the customer from Kartaa so the reply shows in their app.",
        reason="You got this email because it is the Kartaa support address.",
    ),
    # To the person who raised the request, when support answers it in Kartaa. The reply itself stays in the app.
    "support_request_answered": _Email(
        subject="Kartaa support replied: $subject",
        preheader="Open Kartaa to read the reply to your request.",
        heading="We replied to your request",
        intro=("Kartaa support replied to your request \"$subject\" for $business_name.",),
        button=("Read the reply", "$link"),
        note="Reply in Kartaa, on the same request, if you need more help.",
        reason="You got this email because you asked Kartaa support for help.",
    ),
    # Part 3 (issue #699): 7 days before the erase, and once it is done.
    "closure_reminder": _Email(
        subject="7 days left: $business_name will be erased on $erase_on",
        preheader="Download your data or undo the closing before $erase_on.",
        heading="$business_name will be erased on $erase_on",
        intro=(
            "You asked to close $business_name on Kartaa. On $erase_on we erase all its data for good: invoices, "
            "returns, products, customers, uploads and settings.",
            "Until then you can sign in, download all your data, or undo the closing.",
        ),
        button=("Download your data or undo", "$link"),
        outro=("GST law asks you to keep your records for 72 months. Keep the file you download somewhere safe.",),
        reason="You got this email because you own $business_name in Kartaa.",
    ),
    "closure_erased": _Email(
        subject="$business_name has been erased from Kartaa",
        preheader="Its data is gone for good.",
        heading="$business_name has been erased",
        intro=(
            "As you asked, we erased all the data of $business_name from Kartaa today. It can't be brought back.",
            "Copies in our backups are deleted as those backups expire, within 35 days.",
            "Your Kartaa sign-in still works for any other business you belong to.",
        ),
        reason="You got this email because you owned $business_name in Kartaa.",
    ),
    "closure_erased_support": _Email(
        subject="Erased: $business_name",
        preheader="A closed business was erased on day 30.",
        heading="A closed business was erased",
        intro=("$business_name ($gstin) was erased today: $rows records and $files files.",),
        note="Sent to Kartaa support only.",
        reason="You got this email because it is the Kartaa support address.",
    ),
    # Part 4 (issue #699): Settings > Delete my login, to the address the login had.
    "login_deleted": _Email(
        subject="Your Kartaa login has been deleted",
        preheader="You can no longer sign in with this email.",
        heading="Your Kartaa login has been deleted",
        intro=(
            "As you asked, we deleted your Kartaa login. You can no longer sign in with this email, and you were "
            "removed from every business you were a member of.",
            "The businesses keep the invoices and records you worked on. Your name and email are no longer shown "
            "with them.",
        ),
        note="If you didn't do this, contact support.",
        reason="You got this email because it was the email of a Kartaa login.",
    ),
    "closure_undone_support": _Email(
        subject="Undone: $business_name stays on Kartaa",
        preheader="The owner undid the closing.",
        heading="A closing was undone",
        intro=("The owner of $business_name ($gstin) undid the closing. Nothing will be erased.",),
        note="Sent to Kartaa support only.",
        reason="You got this email because it is the Kartaa support address.",
    ),
}

TEMPLATES = frozenset(_TEMPLATES)


@dataclass(frozen=True)
class RenderedEmail:
    subject: str
    text: str
    html: str


def origin() -> str:
    """The site the links and the logo point at: APP_ORIGIN (https://www.kartaa.co.in in production, D-148, #745)."""
    return (os.environ.get("APP_ORIGIN") or DEFAULT_ORIGIN).rstrip("/")


def _one_line(value: str) -> str:
    """No control characters, so a name can't add lines to a subject or the body."""
    return " ".join("".join(c if c.isprintable() else " " for c in value).split())


def _all_text(e: _Email) -> str:
    parts = [e.subject, e.preheader, e.heading, *e.intro, *e.outro, e.note, e.reason]
    if e.button:
        parts += list(e.button)
    return "\n".join(parts) + ("\n$code" if e.code else "")


def _expected(e: _Email) -> set[str]:
    return set(Template(_all_text(e)).get_identifiers()) | (set(e.optional) if e.code else set()) | ({"team"} if e.team else set())


def _values(template: str, params: dict[str, str]) -> tuple[_Email, dict[str, str]]:
    if template not in _TEMPLATES:
        raise ValueError(f"unknown mail template {template!r}")
    e = _TEMPLATES[template]
    expected = _expected(e)
    given = set(params)
    if not (expected - e.optional <= given <= expected) or not all(isinstance(v, str) for v in params.values()):
        raise ValueError(f"mail template {template!r} takes exactly the string params {sorted(expected)}")
    values = {k: _one_line(v) or e.defaults.get(k, "") for k, v in params.items()}
    return e, values


def _fill(s: str, values: dict[str, str], site: str) -> str:
    return Template(s.replace("{origin}", site)).substitute(values)


def _expiry(values: dict[str, str]) -> str:
    minutes = values.get("minutes", "")
    if minutes.isdigit():
        return f"This code is valid for {minutes} minute{'s' if minutes != '1' else ''}."
    return "This code is valid for a short time only."


def render(template: str, params: dict[str, str]) -> tuple[str, str]:
    """(subject, plain-text body). Raises ValueError for an unknown template or wrong parameters."""
    r = render_email(template, params)
    return r.subject, r.text


def render_email(template: str, params: dict[str, str]) -> RenderedEmail:
    """The subject, the plain-text part and the HTML part. Raises ValueError like `render`."""
    e, values = _values(template, params)
    site = origin()
    fill = lambda s: _fill(s, values, site)  # noqa: E731
    subject = fill(e.subject)
    return RenderedEmail(subject, _text(e, values, fill, site), _html(e, values, fill, site, subject))


def _text(e: _Email, values: dict[str, str], fill, site: str) -> str:
    out = [fill(e.heading), *(fill(p) for p in e.intro)]
    if e.code:
        out += [f"Your code: {values['code']}", _expiry(values)]
    if e.button:
        out.append(f"{fill(e.button[0])}: {fill(e.button[1])}")
    out += [fill(p) for p in e.outro]
    out.append(fill(e.note))
    out.append(
        f"--\nKartaa team area\nNeed help? Write to {SUPPORT_EMAIL}\n{values['team']}\n{fill(e.reason)}"
        if e.team
        else "--\nKartaa: GST returns and GST invoices for small businesses\n"
        f"Need help? Write to {SUPPORT_EMAIL}\n{site}\n{fill(e.reason)}"
    )
    return "\n\n".join(out) + "\n"


def _esc(s: str) -> str:
    return html.escape(s, quote=True)


def _linkify(text: str, site: str) -> str:
    """Escape a paragraph, and turn a trailing URL on our site (or the $link params, already on it) into a link."""
    head, sep, tail = text.rpartition(": ")
    if sep and tail.startswith(("https://", "http://")) and " " not in tail:
        return f'{_esc(head)}: <a href="{_esc(tail)}" style="color:{_ACCENT};text-decoration:underline;">{_esc(tail)}</a>'
    return _esc(text)


def _p(content_html: str, *, size: int = 16, color: str = _INK, margin: str = "0 0 16px") -> str:
    return (
        f'<p style="margin:{margin};font-family:{_SANS};font-size:{size}px;line-height:1.55;color:{color};">'
        f"{content_html}</p>"
    )


def _html(e: _Email, values: dict[str, str], fill, site: str, subject: str) -> str:
    body: list[str] = [
        f'<h1 style="margin:0 0 16px;font-family:{_SANS};font-size:22px;line-height:1.3;font-weight:700;color:{_INK};">'
        f"{_esc(fill(e.heading))}</h1>"
    ]
    body += [_p(_linkify(fill(p), site)) for p in e.intro]
    if e.code:
        body.append(
            '<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:8px 0 20px;">'
            f'<tr><td class="code" align="center" style="background:{_ACCENT_SOFT};border:1px solid #c9e2de;border-radius:8px;'
            f'padding:16px 28px;font-family:{_MONO};font-size:34px;line-height:1.1;font-weight:700;'
            f'letter-spacing:8px;color:{_ACCENT};">{_esc(values["code"])}</td></tr></table>'
        )
        body.append(_p(f"<strong>{_esc(_expiry(values))}</strong>", size=14, color=_MUTED))
    if e.button:
        label, url = fill(e.button[0]), fill(e.button[1])
        body.append(
            '<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:8px 0 12px;">'
            f'<tr><td align="center" bgcolor="{_ACCENT}" style="border-radius:6px;background:{_ACCENT};">'
            f'<a href="{_esc(url)}" target="_blank" style="display:inline-block;padding:13px 24px;font-family:{_SANS};'
            f'font-size:16px;font-weight:600;line-height:1.2;color:#ffffff;text-decoration:none;border-radius:6px;">'
            f"{_esc(label)}</a></td></tr></table>"
        )
        body.append(
            _p(
                "Or open this link: "
                f'<a href="{_esc(url)}" style="color:{_ACCENT};text-decoration:underline;word-break:break-all;">'
                f"{_esc(url)}</a>",
                size=13,
                color=_FAINT,
                margin="0 0 20px",
            )
        )
    body += [_p(_linkify(fill(p), site), size=15, color=_MUTED) for p in e.outro]
    body.append(
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>'
        f'<td style="border-top:1px solid {_LINE};padding-top:16px;">'
        + _p(_linkify(fill(e.note), site), size=14, color=_MUTED, margin="0")
        + "</td></tr></table>"
    )
    logo = _esc(site + LOGO_PATH)  # a public picture on the site, whoever the email is for
    home = _esc(values["team"] if e.team else site)
    tagline = "team area" if e.team else "GST returns and GST invoices for small businesses"
    support = (
        f'Need help? Write to <a href="mailto:{SUPPORT_EMAIL}" style="color:{_ACCENT};text-decoration:underline;">'
        f"{SUPPORT_EMAIL}</a>"
    )
    footer = (
        _p(support, size=13, color=_MUTED, margin="0 0 6px")
        + _p(_esc(fill(e.reason)), size=12, color=_FAINT, margin="0 0 6px")
        + _p(
            f'<a href="{home}" style="color:{_FAINT};text-decoration:underline;">Kartaa</a>'
            f" &middot; {tagline}",
            size=12,
            color=_FAINT,
            margin="0",
        )
    )
    # Hidden preview text, padded so the mail app doesn't pull body text (the code) into the inbox preview.
    pad = "&#847;&zwnj;&nbsp;" * 60
    return f"""<!DOCTYPE html>
<html lang="en" xmlns="http://www.w3.org/1999/xhtml">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="x-apple-disable-message-reformatting">
<meta name="color-scheme" content="light">
<meta name="supported-color-schemes" content="light">
<title>{_esc(subject)}</title>
<style>@media only screen and (max-width:480px){{.card{{padding:24px 20px 22px !important;}}.code{{font-size:28px !important;letter-spacing:6px !important;padding:14px 20px !important;}}}}</style>
<!--[if mso]><style>table,td,p,a,h1{{font-family:Arial,sans-serif !important;}}</style><![endif]-->
</head>
<body style="margin:0;padding:0;background:{_PAGE};-webkit-text-size-adjust:100%;">
<div style="display:none;max-height:0;overflow:hidden;mso-hide:all;font-size:1px;line-height:1px;color:{_PAGE};">{_esc(fill(e.preheader))}{pad}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{_PAGE}" style="background:{_PAGE};">
<tr><td align="center" style="padding:24px 12px;">
<!--[if mso]><table role="presentation" width="600" cellpadding="0" cellspacing="0" border="0"><tr><td><![endif]-->
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:600px;">
<tr><td style="padding:4px 8px 16px;">
<a href="{home}" style="text-decoration:none;"><img src="{logo}" width="{LOGO_WIDTH}" height="{LOGO_HEIGHT}" alt="Kartaa" style="display:block;border:0;outline:none;width:{LOGO_WIDTH}px;height:{LOGO_HEIGHT}px;font-family:Georgia,'Times New Roman',serif;font-size:22px;font-weight:700;color:{_ACCENT};"></a>
</td></tr>
<tr><td class="card" bgcolor="#ffffff" style="background:#ffffff;border:1px solid {_LINE};border-top:4px solid {_ACCENT};border-radius:8px;padding:32px 32px 28px;">
{''.join(body)}
</td></tr>
<tr><td style="padding:20px 8px 8px;">
{footer}
</td></tr>
</table>
<!--[if mso]></td></tr></table><![endif]-->
</td></tr>
</table>
</body>
</html>
"""
