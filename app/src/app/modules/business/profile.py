"""The business profile after creation: reading it, editing it, turnover bands,
marketplace channels and the GSTIN lock (LLD-1 §8.2, §8.3, L1-14).

Every function works in the caller's unit of work on the business bound in
app.tenant_id; row-level security scopes each statement to it. Writers take the unit of
work, not just its transaction, because they write the audit row.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from platform_common import audit
from platform_common.errors import Conflict, Invalid
from platform_common.uow import UnitOfWork

from .fiscal import fy_of, previous_fy
from .frequency import BOUND, carry_frequency
from .registration import Address, Registration, blank_to_none, check_state, registration

# ON-2: the three marketplaces and "own sales invoices" (BRD v1.2). One row each in
# business.marketplace_channels, whose column keeps its old name.
MARKETPLACES = ("amazon", "flipkart", "meesho", "own_invoices")

# R2-M1 (D-095): what the business says it is. Optional, several allowed, never gates a route.
BusinessType = Literal[
    "retailer", "wholesaler", "distributor", "manufacturer", "online_seller", "service_provider", "other"
]
BUSINESS_TYPES: tuple[str, ...] = (
    "retailer", "wholesaler", "distributor", "manufacturer", "online_seller", "service_provider", "other",
)


# Transition (D-095): the single-value field of R2-M1 is still accepted and shown for one release so the web app
# can move to the list in its own PR. Distributor stays distributor; retail became retailer.
_LEGACY_IN = {"distributor": "distributor", "retail": "retailer"}
_LEGACY_OUT = {"distributor": "distributor", "retailer": "retail"}


def legacy_to_types(value: str | None) -> list[str]:
    return [] if value is None else [_LEGACY_IN[value]]


def types_to_legacy(types: list[str]) -> str | None:
    """The first of the list that has a single-value name, else None."""
    return next((_LEGACY_OUT[t] for t in types if t in _LEGACY_OUT), None)


def clean_business_types(values: list[str] | None) -> list[str]:
    """Each type once, in the order of BUSINESS_TYPES, so the same choice always reads (and compares) the same."""
    chosen = set(values or [])
    return [t for t in BUSINESS_TYPES if t in chosen]


@dataclass(frozen=True)
class Profile:
    business_id: uuid.UUID
    legal_name: str | None
    trade_name: str | None
    registration_kind: str
    gstin: str | None
    enrolment_number: str | None
    state_code: str
    gstin_locked: bool
    address_line1: str | None
    address_line2: str | None
    city: str | None
    pin: str | None
    address_state_code: str | None
    einvoice_history: str | None
    business_types: list[str]  # R2-M1: zero or more of BUSINESS_TYPES; empty = not chosen
    marketplaces_answered_at: datetime | None
    round_off_total: bool  # D-174: invoice totals to the nearest rupee, with a round-off line
    stock_since: datetime | None  # #800: stock tracking on since then; None = off
    invoicing_enabled: bool  # #814: False = no new invoices, notes or cancellations here
    taxpayer_type: str | None  # #869: regular, composition, casual, non_resident, other; None = not asked yet
    version: int  # bumped by every change the company form can see (If-Match)


@dataclass(frozen=True)
class Readiness:
    ok: bool
    missing: list[str]


@dataclass(frozen=True)
class TurnoverBand:
    fy: str
    band: str
    declared_turnover: Decimal | None
    version: int = 1


@dataclass(frozen=True)
class Channels:
    amazon: bool
    flipkart: bool
    meesho: bool
    own_invoices: bool
    answered: bool


@dataclass(frozen=True)
class BusinessSetup:
    profile_complete: bool
    frequency_set: bool
    marketplaces_answered: bool


_PROFILE = text(
    "select business_id, legal_name, trade_name, registration_kind, gstin, enrolment_number, state_code,"
    " gstin_locked_at is not null as gstin_locked, address_line1, address_line2, city, pin, address_state_code,"
    " einvoice_history, business_types, marketplaces_answered_at, round_off_total, stock_since, invoicing_enabled, taxpayer_type, version from business.profiles"
    " where business_id = nullif(current_setting('app.tenant_id', true), '')::uuid"
)


def get_profile(tx: Session, *, for_update: bool = False) -> Profile | None:
    """The bound business's profile; None if it has none (a business from before S1)."""
    row = tx.execute(text(_PROFILE.text + (" for update" if for_update else ""))).one_or_none()
    return None if row is None else Profile(**row._mapping)


def ready_for_documents(tx: Session) -> Readiness:
    """What the first PDF or export still needs (LLD-1 §8.3, ON-3)."""
    p = get_profile(tx)
    if p is None:
        return Readiness(False, ["legal_name", "address", "gstin"])
    missing = []
    if p.legal_name is None:
        missing.append("legal_name")
    if None in (p.address_line1, p.city, p.pin, p.address_state_code):
        missing.append("address")
    if p.gstin is None:
        missing.append("gstin")  # an enrolment number doesn't make documents in R1 (LLD-1 §15)
    return Readiness(not missing, missing)


# #869: the GST registration types a business can have. Kartaa supports "regular" only; the others are asked so that
# Kartaa can stop instead of preparing a tax invoice or a GSTR-1/3B that such a taxpayer must not file.
TaxpayerType = Literal["regular", "composition", "casual", "non_resident", "other"]
SUPPORTED_TAXPAYER_TYPES = ("regular",)


def taxpayer_type(tx: Session) -> str | None:
    """The bound business's GST registration type, None when it hasn't been asked yet (or there is no profile)."""
    return tx.execute(
        text("select taxpayer_type from business.profiles"
             " where business_id = nullif(current_setting('app.tenant_id', true), '')::uuid")
    ).scalar()


def taxpayer_supported(tx: Session) -> bool:
    """False only for a business that said it is not a regular taxpayer. Not asked yet counts as supported, so a
    business that signed up before #869 is never locked out of its own data; it is asked on its next visit."""
    kind = taxpayer_type(tx)
    return kind is None or kind in SUPPORTED_TAXPAYER_TYPES


class ProfilePatch(BaseModel):
    """PATCH /profile: only the fields sent change. `registration` replaces the whole
    registration; `address` changes only the address fields sent."""

    model_config = ConfigDict(extra="forbid")

    registration: Registration | None = None
    legal_name: str | None = Field(default=None, max_length=200)
    trade_name: str | None = Field(default=None, max_length=200)
    address: Address | None = None
    einvoice_history: Literal["no", "yes", "not_sure"] | None = None
    business_types: list[BusinessType] | None = Field(default=None, max_length=10)  # null or [] clears it
    business_type: Literal["distributor", "retail"] | None = None  # deprecated: use business_types
    round_off_total: bool | None = None  # D-174; null leaves it as it is
    invoicing_enabled: bool | None = None  # #814; null leaves it as it is
    stock_tracking: bool | None = None  # #800: true turns stock on afresh (from now), false turns it off; null leaves it
    taxpayer_type: TaxpayerType | None = None  # #869; null leaves it as it is (it can't be unset once answered)


_UPDATE = text(
    "update business.profiles set legal_name = :legal_name, trade_name = :trade_name,"
    " registration_kind = :registration_kind, gstin = :gstin, enrolment_number = :enrolment_number,"
    " state_code = :state_code, address_line1 = :address_line1, address_line2 = :address_line2, city = :city,"
    " pin = :pin, address_state_code = :address_state_code, einvoice_history = :einvoice_history,"
    " business_types = :business_types, round_off_total = :round_off_total,"
    " invoicing_enabled = :invoicing_enabled, taxpayer_type = :taxpayer_type,"
    " version = version + 1, updated_at = now(), updated_by = :by where business_id = :b"
)
_ADDRESS = {"line1": "address_line1", "line2": "address_line2", "city": "city", "pin": "pin",
            "state_code": "address_state_code"}


def update_profile(uow: UnitOfWork, patch: ProfilePatch, *, today: date, if_match: int | None) -> list[str]:
    """Apply PATCH /profile and return its warnings (LLD-1 §8.2). `if_match` is the
    version the user edited: required, and 409 stale_record if the profile has moved on
    since (L3-9's rule). A registration change after the lock is 409 gstin_locked; before
    it, a new GSTIN keeps the old one's filing frequency (RM41-7)."""
    tx = uow.tx
    if if_match is None:
        raise Invalid("if_match_required", "Send the version you edited as If-Match", field="If-Match")
    p = get_profile(tx, for_update=True)
    if p is None:
        raise Conflict("profile_missing", "This business has no profile yet")
    if p.version != if_match:
        raise Conflict("stale_record", "Someone changed the business details since you opened them",
                       fix="Reload to see their changes, then make yours again")
    sent = patch.model_fields_set
    new = {k: v for k, v in p.__dict__.items()
           if k not in ("business_id", "gstin_locked", "marketplaces_answered_at", "stock_since", "version")}
    warnings: list[str] = []

    if "registration" in sent:
        if patch.registration is None:
            raise Invalid("registration_required", "a business needs a GSTIN or an enrolment number",
                          field="registration")
        gstin, enrolment, state, reg_warnings = registration(tx, patch.registration, today)
        if (patch.registration.kind, gstin, enrolment, state) != (p.registration_kind, p.gstin,
                                                                   p.enrolment_number, p.state_code):
            if p.gstin_locked:
                raise Conflict("gstin_locked", "The GSTIN can't change after the first invoice is finalized")
            new.update(registration_kind=patch.registration.kind, gstin=gstin, enrolment_number=enrolment,
                       state_code=state)
        warnings += reg_warnings
    for name in ("legal_name", "trade_name"):
        if name in sent:
            new[name] = blank_to_none(getattr(patch, name))
    if "einvoice_history" in sent:
        new["einvoice_history"] = patch.einvoice_history
    if "business_types" in sent:
        new["business_types"] = clean_business_types(patch.business_types)
    elif "business_type" in sent:
        new["business_types"] = legacy_to_types(patch.business_type)
    if patch.round_off_total is not None:
        new["round_off_total"] = patch.round_off_total
    if patch.invoicing_enabled is not None:
        new["invoicing_enabled"] = patch.invoicing_enabled
    if patch.taxpayer_type is not None:
        new["taxpayer_type"] = patch.taxpayer_type
    if "address" in sent:
        # null clears the whole address; an object changes only the fields it carries.
        fields = _ADDRESS if patch.address is None else patch.address.model_fields_set
        for field in fields:
            value = None if patch.address is None else getattr(patch.address, field)
            new[_ADDRESS[field]] = value if field in ("pin", "state_code") else blank_to_none(value)
        if new["address_state_code"] is not None and new["address_state_code"] != p.address_state_code:
            check_state(tx, new["address_state_code"], today, "address.state_code")
    if new["address_state_code"] is not None and new["address_state_code"] != new["state_code"]:
        warnings.append("address_state_mismatch")  # a warning, not a refusal (L1-12)

    changed = sorted(k for k, v in new.items() if getattr(p, k) != v)
    stock = patch.stock_tracking is not None and patch.stock_tracking != (p.stock_since is not None)
    if stock:
        changed = sorted([*changed, "stock_tracking"])
    if not changed:
        return warnings
    tx.execute(_UPDATE, {**new, "by": uow.principal.user_id, "b": p.business_id})
    if stock:
        # The database's clock, as stock entries' created_at is: on counts entries made from now on, off stops them.
        tx.execute(text("update business.profiles set stock_since = case when :on then now() end where business_id = :b"),
                   {"on": patch.stock_tracking, "b": p.business_id})
    audit.record(uow, "business.profile_update", "business", p.business_id, data={"fields": changed}
                 | ({"round_off_total": new["round_off_total"]} if "round_off_total" in changed else {})
                 | ({"invoicing_enabled": new["invoicing_enabled"]} if "invoicing_enabled" in changed else {})
                 | ({"taxpayer_type": new["taxpayer_type"]} if "taxpayer_type" in changed else {})
                 | ({"stock_tracking": patch.stock_tracking} if stock else {}))
    if p.gstin is not None and new["gstin"] is not None and new["gstin"] != p.gstin:
        if carry_frequency(uow, p.gstin, new["gstin"]):
            warnings.append("frequency_carried")
    return warnings


def invoicing_enabled(tx: Session) -> bool:
    """#814: whether the bound business makes invoices in Kartaa. Sales asks before it starts, saves or issues an
    invoice, makes a note or cancels. Read under the tenant policy; True for a business with no profile, whose
    invoices are refused for that reason already."""
    return tx.execute(
        text("select invoicing_enabled from business.profiles"
             " where business_id = nullif(current_setting('app.tenant_id', true), '')::uuid")
    ).scalar() is not False


def lock_gstin(uow: UnitOfWork) -> None:
    """L1-14: sales calls this in every live finalize (LLD-4 [S-4]). The first call locks
    the registration and writes the audit row; later calls do nothing."""
    locked = uow.tx.execute(
        # The lock changes what the company form may edit, so it bumps the version too.
        text("update business.profiles set gstin_locked_at = now(), version = version + 1"
             " where business_id = nullif(current_setting('app.tenant_id', true), '')::uuid"
             " and gstin_locked_at is null returning business_id")
    ).scalar()
    if locked is not None:
        audit.record(uow, "business.gstin_locked", "business", locked)


# --- Turnover bands -------------------------------------------------------------------

_BAND = text(f"select fy, band, declared_turnover, version from business.turnover_bands where {BOUND} and fy = :fy")


def turnover_band(tx: Session, fy: str, *, for_update: bool = False) -> TurnoverBand | None:
    row = tx.execute(text(_BAND.text + (" for update" if for_update else "")), {"fy": fy}).one_or_none()
    return None if row is None else TurnoverBand(row.fy, row.band, row.declared_turnover, row.version)


def set_turnover_band(uow: UnitOfWork, fy: str, band: str, declared_turnover: Decimal | None, *,
                      today: date, if_match: int | None = None) -> TurnoverBand:
    """PUT /turnover-bands/{fy}: the current FY or the one before (LLD-1 §8.2). The first
    band for an FY needs no If-Match; changing one needs the version the user saw (409
    stale_record otherwise), like the rest of the settings form."""
    current = fy_of(today)
    if fy not in (current, previous_fy(current)):
        raise Invalid("fy_not_allowed", f"set the band for {current} or {previous_fy(current)}", field="fy")
    params = {"b": uow.principal.business_id, "fy": fy, "band": band, "turnover": declared_turnover,
              "by": uow.principal.user_id}
    existing = turnover_band(uow.tx, fy, for_update=True)
    if existing is None:
        if if_match is not None:  # the user edited a band that isn't there
            raise Conflict("stale_record", "This band changed since you opened it. Reload and try again.",
                           field="If-Match")
        inserted = uow.tx.execute(
            text("insert into business.turnover_bands (business_id, fy, band, declared_turnover, set_by)"
                 " values (:b, :fy, :band, :turnover, :by) on conflict (business_id, fy) do nothing"),
            params,
        ).rowcount
        if not inserted:  # someone else set it first
            raise Conflict("stale_record", "This band changed since you opened it. Reload and try again.",
                           field="If-Match")
        version = 1
    else:
        if if_match is None:
            raise Invalid("if_match_required", "Send the version you edited as If-Match", field="If-Match")
        if if_match != existing.version:
            raise Conflict("stale_record", "This band changed since you opened it. Reload and try again.",
                           field="If-Match")
        uow.tx.execute(
            text("update business.turnover_bands set band = :band, declared_turnover = :turnover,"
                 f" version = version + 1, set_at = now(), set_by = :by where {BOUND} and fy = :fy"),
            params,
        )
        version = existing.version + 1
    audit.record(uow, "business.turnover_band_set", "business", uow.principal.business_id,
                 data={"fy": fy, "band": band})
    return TurnoverBand(fy, band, declared_turnover, version)


# --- Marketplace channels (ON-2) ----------------------------------------------------

def channels(tx: Session) -> Channels:
    """Which marketplaces the business sells on, and whether it has answered. A
    marketplace never answered is off. Answering never touches any data (ON-2)."""
    enabled = dict(tx.execute(text(f"select marketplace, enabled from business.marketplace_channels where {BOUND}")).all())
    answered = tx.execute(
        text("select marketplaces_answered_at is not null from business.profiles"
             " where business_id = nullif(current_setting('app.tenant_id', true), '')::uuid")
    ).scalar()
    return Channels(*(enabled.get(m, False) for m in MARKETPLACES), answered=bool(answered))


def set_channels(uow: UnitOfWork, choice: dict[str, bool]) -> Channels:
    tx, p = uow.tx, uow.principal
    for marketplace in MARKETPLACES:
        tx.execute(
            text("insert into business.marketplace_channels (business_id, marketplace, enabled, changed_by)"
                 " values (:b, :m, :e, :by) on conflict (business_id, marketplace) do update"
                 " set enabled = excluded.enabled, changed_at = now(), changed_by = excluded.changed_by"
                 " where business.marketplace_channels.enabled is distinct from excluded.enabled"),
            {"b": p.business_id, "m": marketplace, "e": choice[marketplace], "by": p.user_id},
        )
    tx.execute(text("update business.profiles set marketplaces_answered_at = now() where business_id = :b"),
               {"b": p.business_id})
    audit.record(uow, "business.channels_update", "business", p.business_id,
                 data={"enabled": [m for m in MARKETPLACES if choice[m]]})
    return channels(tx)


def setup_state(tx: Session) -> BusinessSetup:
    """The business's part of the Home setup checklist (LLD-1 §10)."""
    p = get_profile(tx)
    frequency_set = p is not None and p.gstin is not None and bool(tx.execute(
        text(f"select exists (select 1 from business.filing_frequency_history where {BOUND} and gstin = :g)"), {"g": p.gstin}
    ).scalar())
    return BusinessSetup(
        profile_complete=ready_for_documents(tx).ok,
        frequency_set=frequency_set,
        marketplaces_answered=p is not None and p.marketplaces_answered_at is not None,
    )
