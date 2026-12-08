"""The emails the mailer Lambda sends (LLD-1 §2 mailer/templates), as plain text.

The wording is a first draft for the PO to review; it names no product (not chosen yet)
and no code lifetime (that is refdata). A code never appears in a subject line, which
mail apps show in notifications and lists.

`render` is also the check every Mailer runs before a message leaves the request, so a
missing, extra or non-string parameter fails in tests rather than in the mailer.
"""

from string import Template

_IGNORE = "If this wasn't you, you can ignore this email."
_SECURE = "If you didn't do this, reset your password now."

# name -> (subject, body, defaults for parameters that may be empty)
_TEMPLATES: dict[str, tuple[str, str, dict[str, str]]] = {
    "signup_code": ("Your sign-up code", f"Your sign-up code is $code.\n\n{_IGNORE}", {}),
    "already_registered": (
        "You already have an account",
        "Someone, perhaps you, tried to sign up with this email address. You already have an account:"
        f" sign in, or reset your password if you've forgotten it.\n\n{_IGNORE}",
        {},
    ),
    "reset_code": (
        "Your password reset code",
        f"Your password reset code is $code.\n\n{_IGNORE} Your password hasn't changed.",
        {},
    ),
    "reset_no_account": (
        "Password reset",
        "Someone asked to reset the password for this email address, but no account uses it."
        f" If that was you, you may have signed up with a different address.\n\n{_IGNORE}",
        {},
    ),
    "password_changed": (
        "Your password was changed",
        f"Your password was just changed, and you've been signed out everywhere else.\n\n{_SECURE}",
        {},
    ),
    "totp_on": ("Two-step sign-in is on", f"Two-step sign-in with an authenticator app is now on.\n\n{_SECURE}", {}),
    "totp_off": ("Two-step sign-in is off", f"Two-step sign-in with an authenticator app is now off.\n\n{_SECURE}", {}),
    # TOTP recovery by support (LLD-2 §6.3). The code goes only to the account's address; the
    # user reads it to support, never the other way round.
    "totp_recovery_code": (
        "Your code for support",
        "Support is helping you turn off two-step sign-in. Your code is $code.\n\nRead it to the support"
        " person only if you contacted support yourself. If you didn't, ignore this email: nothing changes"
        " without the code.",
        {},
    ),
    "totp_off_by_support": (
        "Support turned off two-step sign-in",
        "Support removed two-step sign-in from your account, and you've been signed out everywhere."
        f" Sign in with your password and turn it on again from your profile.\n\n{_SECURE}",
        {},
    ),
    # Local demo only (never sent in AWS: see identity/demo_hint.py). The fake provider's two-step code is not what an
    # authenticator app shows, so the demo prints it where the sign-up codes are printed.
    "demo_totp_code": ("Local demo: your two-step code", "Local demo only. Your two-step code is $code.", {}),
    "invitation": (
        "$inviter_name invited you to join $business_name",
        "$inviter_name invited you to join $business_name as $role_label.\n\nAccept the invitation: $link\n\n"
        "If you weren't expecting this, you can ignore this email.",
        {"business_name": "their business"},
    ),
    # Due-date reminders (issue #616, D-143), to each owner of the business. "when": "due in 3 days", "due today",
    # "overdue"; "due_line": "is due on 11-12-2026" or "was due on ... and is not marked filed in Kartaa yet";
    # "settings_link": the owner's on/off setting (#622).
    "return_due": (
        "$form_name for $period_label is $when",
        "$business_name: $form_name for $period_label $due_line.\n\nSee what is ready and get your files in Kartaa:"
        " $link\n\nFiled it outside Kartaa already? Mark it filed in Kartaa and the reminders stop for that return."
        "\n\nYou get this email because you own $business_name in Kartaa. To stop these emails, turn them off in"
        " Settings > Email reminders: $settings_link",
        {},
    ),
}

TEMPLATES = frozenset(_TEMPLATES)


def _one_line(value: str) -> str:
    """No control characters, so a name can't add lines to a subject or the body."""
    return " ".join("".join(c if c.isprintable() else " " for c in value).split())


def render(template: str, params: dict[str, str]) -> tuple[str, str]:
    """(subject, body). Raises ValueError for an unknown template or wrong parameters."""
    if template not in _TEMPLATES:
        raise ValueError(f"unknown mail template {template!r}")
    subject, body, defaults = _TEMPLATES[template]
    expected = set(Template(subject).get_identifiers()) | set(Template(body).get_identifiers())
    if set(params) != expected or not all(isinstance(v, str) for v in params.values()):
        raise ValueError(f"mail template {template!r} takes exactly the string params {sorted(expected)}")
    values = {k: _one_line(v) or defaults.get(k, "") for k, v in params.items()}
    return Template(subject).substitute(values), Template(body).substitute(values)
