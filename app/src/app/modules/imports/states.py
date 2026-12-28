"""State names as marketplaces and invoices write them (#918). Refdata holds each state's official name; reports also use
other spellings and former names. Only names that can mean one state are listed: anything else stays unread, and its row
is held for the seller to pick the state."""

from datetime import date

from app.modules.refdata import state_codes
from platform_common.uow import UnitOfWork

# other spelling or former name -> the official name in refdata, both case-folded
OTHER_NAMES = {
    "chattisgarh": "chhattisgarh", "chhatisgarh": "chhattisgarh", "chattishgarh": "chhattisgarh",
    "orissa": "odisha", "pondicherry": "puducherry", "uttaranchal": "uttarakhand", "telengana": "telangana",
    "tamilnadu": "tamil nadu", "new delhi": "delhi",
}  # fmt: skip


def codes_by_text(uow: UnitOfWork, today: date) -> dict[str, str]:
    """Case-folded text -> state code: each code, each official name ("&" also read for "and"), and the names above."""
    out: dict[str, str] = {}
    for code, name in state_codes(uow.tx, today):
        folded = " ".join(name.split()).casefold()
        out[code.casefold()] = out[folded] = out[folded.replace(" and ", " & ")] = code
    return {**{other: out[name] for other, name in OTHER_NAMES.items() if name in out}, **out}
