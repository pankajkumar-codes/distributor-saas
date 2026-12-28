"""Business routes (LLD-1 §8.2), all under /api/v1/b/{business_id} on business_uow.

Reads are open to any member (billing and CA included) and run as app_ro; writes need
settings.edit (owner, admin). A non-member, or a role without the permission, gets the
same 404 as an unknown business.

POST /filing-profile/frequency is served by filing's router (LLD-5 §11, erratum L5-9,
issue #476): it supersedes the empty returns a change replaces, which business can't see.
Business keeps the rules in `frequency.add_frequency_row` and the row's reply shape
(`frequency.FrequencyRowOut`).
"""

import base64
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Path, Response
from pydantic import BaseModel, ConfigDict, Field

from app.modules.refdata import RefdataMissing, state_name, value_on
from platform_common.clock import Clock, get_clock
from platform_common.errors import Conflict, Deny
from platform_common.etag import if_match_version, set_etag
from platform_common.permissions import Permission, require
from platform_common.uow import BusinessUoW

from . import frequency as freq
from . import profile as prof
from . import marketplace_settings as mkt
from . import series
from . import logo as logo_mod
from . import signature as sig
from .fiscal import fy_of, previous_fy
from .registration import STATE

router = APIRouter(prefix="/b/{business_id}", tags=["business"])
EDIT = [Depends(require(Permission.SETTINGS_EDIT))]
Band = Literal["up_to_threshold", "above_threshold"]
Frequency = Literal["monthly", "quarterly"]
FY = r"^[0-9]{4}-[0-9]{2}$"
MONEY = r"^[0-9]{1,16}(\.[0-9]{1,2})?$"  # decimal string, never a JSON number (LLD-0 §3.6)


# --- Shapes ---------------------------------------------------------------------------

class RegistrationOut(BaseModel):
    kind: Literal["gstin", "enrolment"]
    gstin: str | None
    enrolment_number: str | None
    state_code: str = Field(pattern=STATE)
    state_name: str | None
    locked: bool  # L1-14: fixed once the first live document is finalized


class AddressOut(BaseModel):
    line1: str | None
    line2: str | None
    city: str | None
    pin: str | None
    state_code: str | None


class TurnoverBandOut(BaseModel):
    fy: str
    band: Band
    declared_turnover: str | None  # decimal string
    version: int  # send as If-Match to change this band


class ReadinessOut(BaseModel):
    ok: bool
    missing: list[Literal["legal_name", "address", "gstin"]]


class ProfileOut(BaseModel):
    business_id: str
    legal_name: str | None
    trade_name: str | None
    registration: RegistrationOut
    address: AddressOut
    einvoice_history: Literal["no", "yes", "not_sure"] | None
    business_types: list[prof.BusinessType]  # empty: not chosen
    business_type: Literal["distributor", "retail"] | None  # deprecated: first of business_types that has this name
    turnover_band: TurnoverBandOut | None  # the current FY's
    previous_turnover_band: TurnoverBandOut | None  # last FY's; HSN digits and e-invoicing read it ([S4P-1])
    ready_for_documents: ReadinessOut
    invoicing_enabled: bool  # #814: off, the business makes no new invoices, notes or cancellations here
    round_off_total: bool  # D-174: new invoices round their total to the nearest rupee
    stock_tracking: bool  # #800: stock is tracked; off for every business until it turns it on
    stock_since: datetime | None  # #800: when it was last turned on; entries from before don't count
    # #869: the GST registration type; null = not asked yet. Only "regular" can make invoices and prepare returns here.
    taxpayer_type: Literal["regular", "composition", "casual", "non_resident", "other"] | None
    version: int  # send it back as If-Match on PATCH; also the ETag


class ProfileUpdateOut(BaseModel):
    profile: ProfileOut
    warnings: list[str]  # address_state_mismatch, pan_shape, gstin_not_z, frequency_carried


class TurnoverBandIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    band: Band
    declared_turnover: str | None = Field(default=None, pattern=MONEY)


class CurrentFrequencyOut(BaseModel):
    frequency: Frequency
    effective_from: date


class WindowOut(BaseModel):
    for_quarter: date
    opens: date | None  # null: unknown until the GST expert's refdata rows are loaded
    closes: date | None


class FilingProfileOut(BaseModel):
    gstin: str | None
    current: CurrentFrequencyOut | None
    history: list[freq.FrequencyRowOut]
    window: WindowOut
    warnings: list[str]
    earlier_starts: list[date]  # quarters before the first one that may still be added (D-216), oldest first


class ChannelsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amazon: bool
    flipkart: bool
    meesho: bool
    own_invoices: bool  # required: a stale client must not silently turn it off


class ChannelsOut(ChannelsIn):
    model_config = ConfigDict(extra="ignore")
    answered: bool


def _profile_out(uow, today: date) -> ProfileOut:
    p = prof.get_profile(uow.tx)
    if p is None:
        raise Deny("not_found")
    band = prof.turnover_band(uow.tx, fy_of(today))
    previous = prof.turnover_band(uow.tx, previous_fy(fy_of(today)))
    ready = prof.ready_for_documents(uow.tx)
    return ProfileOut(
        business_id=str(p.business_id),
        legal_name=p.legal_name,
        trade_name=p.trade_name,
        registration=RegistrationOut(
            kind=p.registration_kind, gstin=p.gstin, enrolment_number=p.enrolment_number, state_code=p.state_code,
            state_name=state_name(uow.tx, p.state_code, today), locked=p.gstin_locked,
        ),
        address=AddressOut(line1=p.address_line1, line2=p.address_line2, city=p.city, pin=p.pin,
                           state_code=p.address_state_code),
        einvoice_history=p.einvoice_history,
        business_types=p.business_types,
        business_type=prof.types_to_legacy(p.business_types),
        turnover_band=None if band is None else _band_out(band),
        previous_turnover_band=None if previous is None else _band_out(previous),
        ready_for_documents=ReadinessOut(ok=ready.ok, missing=ready.missing),
        invoicing_enabled=p.invoicing_enabled,
        round_off_total=p.round_off_total,
        stock_tracking=p.stock_since is not None,
        stock_since=p.stock_since,
        taxpayer_type=p.taxpayer_type,
        version=p.version,
    )


def _band_out(band: prof.TurnoverBand) -> TurnoverBandOut:
    turnover = None if band.declared_turnover is None else str(band.declared_turnover)
    return TurnoverBandOut(fy=band.fy, band=band.band, declared_turnover=turnover, version=band.version)


Today = Annotated[Clock, Depends(get_clock)]


# --- Profile --------------------------------------------------------------------------

@router.get("/profile")
def get_profile(uow: BusinessUoW, clock: Today, response: Response) -> ProfileOut:
    uow.become_read_only()
    out = _profile_out(uow, clock.today())
    set_etag(response, out.version)
    return out


@router.patch("/profile", dependencies=EDIT, responses={409: {"description": "stale_record or gstin_locked"}})
def patch_profile(
    body: prof.ProfilePatch,
    uow: BusinessUoW,
    clock: Today,
    response: Response,
    if_match: Annotated[str | None, Header(alias="If-Match")] = None,
) -> ProfileUpdateOut:
    """If-Match is required: the version (or ETag) from GET /profile. If the business
    details changed since, 409 stale_record and nothing is saved (L3-9's rule)."""
    warnings = prof.update_profile(uow, body, today=clock.today(), if_match=if_match_version(if_match))
    out = _profile_out(uow, clock.today())
    set_etag(response, out.version)
    return ProfileUpdateOut(profile=out, warnings=warnings)


@router.put("/turnover-bands/{fy}", dependencies=EDIT)
def put_turnover_band(
    body: TurnoverBandIn,
    uow: BusinessUoW,
    clock: Today,
    fy: Annotated[str, Path(pattern=FY)],
    response: Response,
    if_match: Annotated[str | None, Header(alias="If-Match")] = None,
) -> TurnoverBandOut:
    """The first band for an FY needs no If-Match; changing one needs the version shown
    (strict: a weak tag or `*` is 409, see platform_common.etag). The reply's ETag is
    the version to send next."""
    turnover = None if body.declared_turnover is None else Decimal(body.declared_turnover)
    band = prof.set_turnover_band(
        uow, fy, body.band, turnover, today=clock.today(), if_match=if_match_version(if_match)
    )
    set_etag(response, band.version)
    return _band_out(band)


# --- Filing profile -------------------------------------------------------------------

@router.get("/filing-profile")
def get_filing_profile(uow: BusinessUoW, clock: Today) -> FilingProfileOut:
    uow.become_read_only()
    f = freq.filing_profile(uow.tx, today=clock.today())
    return FilingProfileOut(
        gstin=f.gstin,
        current=None if f.current is None else CurrentFrequencyOut(
            frequency=f.current.frequency, effective_from=f.current.effective_from),
        history=[freq.row_out(r) for r in f.history],
        window=WindowOut(for_quarter=f.window.for_quarter, opens=f.window.opens, closes=f.window.closes),
        warnings=f.warnings,
        earlier_starts=f.earlier_starts,
    )


# --- Marketplace channels -------------------------------------------------------------

def _channels_out(c: prof.Channels) -> ChannelsOut:
    return ChannelsOut(amazon=c.amazon, flipkart=c.flipkart, meesho=c.meesho, own_invoices=c.own_invoices,
                       answered=c.answered)


@router.get("/channels")
def get_channels(uow: BusinessUoW) -> ChannelsOut:
    uow.become_read_only()
    return _channels_out(prof.channels(uow.tx))


@router.put("/channels", dependencies=EDIT)
def put_channels(body: ChannelsIn, uow: BusinessUoW) -> ChannelsOut:
    return _channels_out(prof.set_channels(uow, body.model_dump()))


# --- Marketplace settings (D-127, issue #544) -----------------------------------------

class OperatorGstinIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: str = Field(max_length=40)  # what the seller typed; trimmed and upper-cased by the server


class OperatorGstinOut(BaseModel):
    marketplace: Literal["flipkart", "amazon"]
    value: str | None  # null until the seller enters it
    warnings: list[str]  # plain sentences; a warning never blocks saving


class DefaultUnitIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: str = Field(max_length=10)  # a code from the portal's unit list; the server upper-cases it


class MarketplaceSettingsOut(BaseModel):
    flipkart_gstin: OperatorGstinOut
    amazon_gstin: OperatorGstinOut
    default_units: dict[str, str | None]  # amazon, flipkart, meesho, own_invoices -> the portal unit (UQC) chosen, null until chosen


def _operator_out(marketplace: str, got: mkt.OperatorGstin) -> OperatorGstinOut:
    return OperatorGstinOut(marketplace=marketplace, value=got.value, warnings=[mkt.WARNING_TEXT[w] for w in got.warnings])


@router.get("/marketplace-settings")
def get_marketplace_settings(uow: BusinessUoW) -> MarketplaceSettingsOut:
    uow.become_read_only()
    return MarketplaceSettingsOut(
        flipkart_gstin=_operator_out("flipkart", mkt.current(uow.tx, "flipkart")),
        amazon_gstin=_operator_out("amazon", mkt.current(uow.tx, "amazon")),
        default_units={m: mkt.default_unit(uow.tx, m) for m in mkt.UNIT_SOURCES})


@router.put("/marketplace-settings/flipkart-gstin", dependencies=EDIT)
def put_flipkart_gstin(body: OperatorGstinIn, uow: BusinessUoW, clock: Today) -> OperatorGstinOut:
    """Flipkart's GSTIN for the seller's state, the e-commerce operator GSTIN GSTR-1 needs for Table 7 type E (owner and
    admin). Checked for format, checksum and a real state code; a state other than the business's own, or a 14th
    character other than C, comes back as a warning. Saved as a new version only when it changes."""
    return _operator_out("flipkart", mkt.set_operator_gstin(uow, "flipkart", body.value, clock.today()))


@router.put("/marketplace-settings/amazon-gstin", dependencies=EDIT)
def put_amazon_gstin(body: OperatorGstinIn, uow: BusinessUoW, clock: Today) -> OperatorGstinOut:
    """Amazon's GSTIN for the seller's state (#626, A7): Amazon's tax reports do not carry it, and GSTR-1 needs it for
    Table 7 type E and for B2B sales through Amazon (owner and admin). Same checks as Flipkart's; also a warning when it is
    the seller's own GSTIN or the one entered for Flipkart. Saved as a new version only when it changes."""
    return _operator_out("amazon", mkt.set_operator_gstin(uow, "amazon", body.value, clock.today()))


@router.put("/marketplace-settings/default-unit/{marketplace}", dependencies=EDIT)
def put_default_unit(marketplace: mkt.UnitSource, body: DefaultUnitIn, uow: BusinessUoW, clock: Today) -> dict[str, str]:
    """The unit (UQC) to use for a marketplace's lines when no product gives one, or for the seller's own invoices read
    from a PDF that prints no unit (`own_invoices`, #852) (owner and admin). The code must be on
    the portal's list; no unit is preselected or guessed. Saved as a new version only when it changes."""
    return {"marketplace": marketplace, "value": mkt.set_default_unit(uow, marketplace, body.value, clock.today())}


# --- Invoice signature (#601, D-138) ------------------------------------------------------

class SignatureImageOut(BaseModel):
    content_type: Literal["image/png", "image/jpeg"]
    width: int
    height: int
    saved_at: str  # ISO 8601 date-time
    image: str  # a data: URL of the picture, for the preview (at most 100 KB; 50 KB for one saved since #760)


class SignatureOut(BaseModel):
    available: bool  # the platform switch invoice.signature.enabled is on; while off, Settings shows no signature page
    signature: SignatureImageOut | None  # null: none set, or removed


class SignatureIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    image: Annotated[str, Field(max_length=sig.MAX_BASE64 + 64)]  # base64 PNG or JPEG (a data: URL is accepted too)


def _signature_out(uow: BusinessUoW, today: date) -> SignatureOut:
    if not sig.enabled(uow.tx, today):
        return SignatureOut(available=False, signature=None)
    s = sig.current(uow.tx)
    if s is None:
        return SignatureOut(available=True, signature=None)
    data = base64.b64encode(s.image).decode()
    return SignatureOut(available=True, signature=SignatureImageOut(
        content_type=s.content_type, width=s.width, height=s.height, saved_at=s.created_at.isoformat(),
        image=f"data:{s.content_type};base64,{data}"))


@router.get("/signature", dependencies=[Depends(require(Permission.DOCUMENTS_VIEW))])
def get_signature(uow: BusinessUoW, clock: Today) -> SignatureOut:
    """The business's invoice signature, if any, and whether the feature is switched on. Anyone who may view invoices
    may read it: it prints on the documents they see."""
    uow.become_read_only()
    return _signature_out(uow, clock.today())


@router.put("/signature", dependencies=EDIT, responses={404: {"description": "the feature is switched off"}})
def put_signature(body: SignatureIn, uow: BusinessUoW, clock: Today) -> SignatureOut:
    """Saves a signature picture (owner and admin): PNG or JPEG, at most 50 KB and 800 x 300 pixels, 2 to 8 times as wide
    as tall, checked from the file's own bytes. It prints on documents finalized from now on; documents already issued keep what they had."""
    sig.require_enabled(uow.tx, clock.today())
    sig.save(uow, body.image)
    return _signature_out(uow, clock.today())


@router.delete("/signature", dependencies=EDIT, responses={404: {"description": "the feature is switched off"}})
def delete_signature(uow: BusinessUoW, clock: Today) -> SignatureOut:
    """Removes the signature from documents finalized from now on (owner and admin). Documents already issued keep it."""
    sig.require_enabled(uow.tx, clock.today())
    sig.remove(uow)
    return _signature_out(uow, clock.today())


# --- Invoice logo (#613) ------------------------------------------------------------------

class LogoImageOut(BaseModel):
    content_type: Literal["image/png", "image/jpeg"]
    width: int
    height: int
    saved_at: str  # ISO 8601 date-time
    image: str  # a data: URL of the picture, for the preview (at most 200 KB; 100 KB for one saved since #760)


class LogoOut(BaseModel):
    available: bool  # the platform switch invoice.logo.enabled is on; while off, Settings shows no logo page
    logo: LogoImageOut | None  # null: none set, or removed


class LogoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    image: Annotated[str, Field(max_length=logo_mod.MAX_BASE64 + 64)]  # base64 PNG or JPEG (a data: URL is accepted too)


def _logo_out(uow: BusinessUoW, today: date) -> LogoOut:
    if not logo_mod.enabled(uow.tx, today):
        return LogoOut(available=False, logo=None)
    lg = logo_mod.current(uow.tx)
    if lg is None:
        return LogoOut(available=True, logo=None)
    data = base64.b64encode(lg.image).decode()
    return LogoOut(available=True, logo=LogoImageOut(
        content_type=lg.content_type, width=lg.width, height=lg.height, saved_at=lg.created_at.isoformat(),
        image=f"data:{lg.content_type};base64,{data}"))


@router.get("/logo", dependencies=[Depends(require(Permission.DOCUMENTS_VIEW))])
def get_logo(uow: BusinessUoW, clock: Today) -> LogoOut:
    """The business's invoice logo, if any, and whether the feature is switched on. Anyone who may view invoices may
    read it: it prints on the documents they see."""
    uow.become_read_only()
    return _logo_out(uow, clock.today())


@router.put("/logo", dependencies=EDIT, responses={404: {"description": "the feature is switched off"}})
def put_logo(body: LogoIn, uow: BusinessUoW, clock: Today) -> LogoOut:
    """Saves a logo (owner and admin): PNG or JPEG, at most 100 KB and 800 x 400 pixels, square or up to 4 times as wide
    as tall, checked from the file's own bytes. It prints on documents finalized from now on; documents already issued keep what they had."""
    logo_mod.require_enabled(uow.tx, clock.today())
    logo_mod.save(uow, body.image)
    return _logo_out(uow, clock.today())


@router.delete("/logo", dependencies=EDIT, responses={404: {"description": "the feature is switched off"}})
def delete_logo(uow: BusinessUoW, clock: Today) -> LogoOut:
    """Removes the logo from documents finalized from now on (owner and admin). Documents already issued keep it."""
    logo_mod.require_enabled(uow.tx, clock.today())
    logo_mod.remove(uow)
    return _logo_out(uow, clock.today())


# --- Invoice numbering (#461) ---------------------------------------------------------

NumberedKind = Literal["invoice", "credit_note", "debit_note"]
_KIND_LABEL = {"invoice": "Tax invoice", "credit_note": "Credit note", "debit_note": "Debit note"}


class SeriesOut(BaseModel):
    kind: NumberedKind
    label: str
    prefix: str
    first_number: int  # continues a series begun in other software; used only by the FY's first series of the kind
    width: int
    # The first number of the year's first series dated today, e.g. INV/26-11/000001 (first_number applied). Under the
    # monthly scope every later month starts at 1; the screen says so (Staff review of #463).
    next_number: str
    saved: bool  # false: the default, nothing saved yet
    issued_in_app: bool  # every kind is issued in Kartaa since debit notes (#456 part 3); kept for the screen


class NumberingOut(BaseModel):
    series: list[SeriesOut]
    scope: str  # refdata sales.numbering_scope today: gstin_kind_month is a series per month of the document's date
    max_length: int  # Rule 46(b): characters in a number (refdata invoice.number.max_length)
    max_prefix_length: int
    live: bool  # this business issues live numbers (practice_mode off for invoices)
    live_available: bool  # the platform switch sales.finalize.live is on; while off, every document is a practice one
    invoicing: bool  # #814: the business's own switch; the screens read it here, with the numbering they already ask for


class SeriesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prefix: Annotated[str, Field(max_length=16)]
    first_number: Annotated[int, Field(ge=1)] = 1


class NumberingIn(BaseModel):
    """Only the kinds sent change. Live numbering is switched by POST /numbering/live, not here."""

    model_config = ConfigDict(extra="forbid")

    invoice: SeriesIn | None = None
    credit_note: SeriesIn | None = None
    debit_note: SeriesIn | None = None


def _numbering_rules(uow: BusinessUoW, today: date) -> tuple[str, int, bool]:
    scope = value_on(uow.tx, "sales.numbering_scope", today)
    max_length = value_on(uow.tx, "invoice.number.max_length", today)
    try:
        live_available = value_on(uow.tx, "sales.finalize.live", today) is True
    except RefdataMissing:
        live_available = False
    return scope, max_length, live_available


def _numbering_out(uow: BusinessUoW, n: series.Numbering, today: date) -> NumberingOut:
    scope, max_length, live_available = _numbering_rules(uow, today)
    return NumberingOut(
        series=[SeriesOut(kind=s.kind, label=_KIND_LABEL[s.kind], prefix=s.prefix, first_number=s.first_value,
                          width=s.width, next_number=series.number_preview(s.prefix, s.width, s.first_value, scope, today),
                          saved=s.kind in n.saved, issued_in_app=True) for s in n.settings],
        scope=scope, max_length=max_length, max_prefix_length=series.max_prefix_length(series.WIDTH, scope, max_length),
        live=not next(s for s in n.settings if s.kind == "invoice").practice_mode, live_available=live_available,
        invoicing=prof.invoicing_enabled(uow.tx),
    )


@router.get("/numbering", dependencies=[Depends(require(Permission.DOCUMENTS_VIEW))])
def get_numbering(uow: BusinessUoW, clock: Today) -> NumberingOut:
    """The prefix and first number of each numbered document type, saved or the default, with a preview of the number
    a new series dated today would start with. Anyone who may view invoices may read it."""
    uow.become_read_only()
    return _numbering_out(uow, series.numbering(uow.tx), clock.today())


@router.post("/numbering/live", dependencies=EDIT)
def turn_on_live_numbering(uow: BusinessUoW, clock: Today) -> NumberingOut:
    """Turns on live numbering for this business (#477, D-121): from now on its invoices, credit notes and debit notes
    get live numbers (INV/YY-MM/NNNNNN) and go into GST filing. Owner only, refused while the platform switch for live
    numbers is off, and not undone here. Calling it again changes nothing."""
    if uow.principal.role != "owner":
        raise Conflict("owner_rule", "Only an owner can turn on live numbering")
    if not _numbering_rules(uow, clock.today())[2]:
        raise Conflict("live_numbering_unavailable", "Live invoice numbers aren't available yet")
    return _numbering_out(uow, series.set_live(uow), clock.today())


@router.put("/numbering", dependencies=EDIT)
def put_numbering(body: NumberingIn, uow: BusinessUoW, clock: Today) -> NumberingOut:
    """Saves the prefixes (owner and admin). Each prefix must leave every number within GST's 16 characters, and two
    document types may not share one. A series already started keeps its prefix; the change applies from the next."""
    scope, max_length, _ = _numbering_rules(uow, clock.today())
    sent = {k: v for k, v in body.model_dump().items() if v is not None}
    return _numbering_out(uow, series.set_numbering(uow, sent, scope=scope, max_length=max_length), clock.today())
