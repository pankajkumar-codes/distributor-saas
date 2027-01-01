"""What business offers the rest of the app (LLD-1 §9).

Every function takes the caller's transaction (`uow.tx`) and never opens or commits one.
Tenant rows are reached under row-level security: the business is the one bound in
app.tenant_id, except business_card, which reads under app_ro through profile_card_ro.
Writers that record an audit row (lock_gstin, add_frequency_row) take the unit of work.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from ..data_export import export_tables
from ..fiscal import (
    add_months,
    fy_of,
    fy_quarter_label,
    fy_start,
    fy_quarters,
    gstin_pan,
    gstin_state,
    is_fy,
    previous_fy,
    quarter_months,
    quarter_start,
)
from ..frequency import FrequencyRow, FrequencyRowOut, add_frequency_row, filing_frequency_on, first_filing_quarter, row_out as frequency_row_out
from ..gstin import GstinCheck, check_gstin
from ..gstin import message as gstin_message
from ..profile import (
    BusinessSetup,
    BusinessType,
    Channels,
    Profile,
    Readiness,
    channels,
    clean_business_types,
    legacy_to_types,
    get_profile,
    invoicing_enabled,
    lock_gstin,
    ready_for_documents,
    setup_state,
    taxpayer_supported,
)
from ..marketplace_settings import default_unit as marketplace_default_unit
from ..marketplace_settings import OPERATOR_GSTIN_MARKETPLACES, UNIT_SOURCES
from ..marketplace_settings import operator_gstin as marketplace_operator_gstin
from ..registration import Address, Registration, blank_to_none, check_state, registration
from ..series import SeriesSetting, default_series_setting, series_setting
from ..logo import logo_for_file, logo_for_print, logo_image
from ..signature import signature_for_print, signature_image
from ..thresholds import (
    EinvoiceStatus,
    HsnBandMissing,
    einvoice_status,
    hsn_b2c_relief,
    hsn_band_missing,
    hsn_min_digits,
)

__all__ = [
    "export_tables",
    "stock_since",
    "invoicing_enabled",
    "taxpayer_supported",
    "TAXPAYER_NOT_SUPPORTED",
    "Address",
    "BusinessCard",
    "BusinessSetup",
    "Channels",
    "EinvoiceStatus",
    "FrequencyRow",
    "FrequencyRowOut",
    "GstinCheck",
    "NewBusinessProfile",
    "Profile",
    "Readiness",
    "Registration",
    "add_frequency_row",
    "add_months",
    "business_card",
    "channels",
    "check_gstin",
    "create_profile",
    "display_name",
    "einvoice_status",
    "filing_frequency_on",
    "first_filing_quarter",
    "frequency_row_out",
    "fy_of",
    "fy_start",
    "fy_quarter_label",
    "fy_quarters",
    "gstin_pan",
    "gstin_state",
    "is_fy",
    "get_profile",
    "gstin_message",
    "HsnBandMissing",
    "hsn_b2c_relief",
    "hsn_band_missing",
    "hsn_min_digits",
    "lock_gstin",
    "marketplace_default_unit",
    "marketplace_operator_gstin",
    "OPERATOR_GSTIN_MARKETPLACES",
    "UNIT_SOURCES",
    "previous_fy",
    "quarter_months",
    "quarter_start",
    "ready_for_documents",
    "SeriesSetting",
    "series_setting",
    "logo_for_file",
    "logo_for_print",
    "logo_image",
    "signature_for_print",
    "signature_image",
    "default_series_setting",
    "setup_state",
]


# #869: what a business that said it isn't a regular taxpayer is told wherever invoicing or returns would start.
TAXPAYER_NOT_SUPPORTED = ("Kartaa supports regular GST taxpayers only for now, so invoices and GST returns are off for "
                          "this business.")


class NewBusinessProfile(BaseModel):
    """The body of POST /api/v1/b (LLD-1 §5.10)."""

    registration: Registration
    legal_name: str | None = Field(default=None, max_length=200)
    trade_name: str | None = Field(default=None, max_length=200)
    address: Address | None = None
    turnover_band: Literal["up_to_threshold", "above_threshold"]
    einvoice_history: Literal["no", "yes", "not_sure"]
    business_types: list[BusinessType] | None = Field(default=None, max_length=7)  # R2-M1; optional
    business_type: Literal["distributor", "retail"] | None = None  # deprecated: use business_types
    invoicing_enabled: bool = True  # #816: False when the person signs up only for GST returns (the #814 switch)
    # #869: asked at sign-up; optional here so an older client still signs up (the business is then asked later).
    taxpayer_type: Literal["regular", "composition", "casual", "non_resident", "other"] | None = None


@dataclass(frozen=True)
class BusinessCard:
    business_id: uuid.UUID
    display_name: str  # trade name, else legal name, else the GSTIN or enrolment number
    gstin: str | None
    state_code: str


_INSERT_PROFILE = text(
    "insert into business.profiles (business_id, legal_name, trade_name, registration_kind, gstin,"
    " enrolment_number, state_code, address_line1, address_line2, city, pin, address_state_code,"
    " einvoice_history, business_types, invoicing_enabled, taxpayer_type, updated_by)"
    " values (:b, :legal_name, :trade_name, :kind, :gstin, :enrolment_number, :state_code, :line1, :line2,"
    " :city, :pin, :address_state_code, :einvoice_history, :business_types, :invoicing_enabled, :taxpayer_type, :by)"
)
_INSERT_BAND = text(
    "insert into business.turnover_bands (business_id, fy, band, set_by) values (:b, :fy, :band, :by)"
)


def create_profile(tx: Session, business_id: uuid.UUID, profile_in: NewBusinessProfile, *,
                   by: uuid.UUID, today: date) -> list[str]:
    """The new business's profile and its current-FY turnover band, in the caller's
    transaction, with app.tenant_id already bound to `business_id`. Returns warning codes
    (pan_shape, gstin_not_z, address_state_mismatch); refuses with Invalid."""
    gstin, enrolment, state, warnings = registration(tx, profile_in.registration, today)
    address = profile_in.address or Address()
    if address.state_code is not None:
        check_state(tx, address.state_code, today, "address.state_code")
        if address.state_code != state:
            warnings.append("address_state_mismatch")  # a warning, not a refusal (L1-12)
    tx.execute(
        _INSERT_PROFILE,
        {
            "b": business_id,
            "legal_name": blank_to_none(profile_in.legal_name),
            "trade_name": blank_to_none(profile_in.trade_name),
            "kind": profile_in.registration.kind,
            "gstin": gstin,
            "enrolment_number": enrolment,
            "state_code": state,
            "line1": blank_to_none(address.line1),
            "line2": blank_to_none(address.line2),
            "city": blank_to_none(address.city),
            "pin": address.pin,
            "address_state_code": address.state_code,
            "einvoice_history": profile_in.einvoice_history,
            "business_types": clean_business_types(
                profile_in.business_types if profile_in.business_types is not None
                else legacy_to_types(profile_in.business_type)),
            "invoicing_enabled": profile_in.invoicing_enabled,
            "taxpayer_type": profile_in.taxpayer_type,
            "by": by,
        },
    )
    tx.execute(_INSERT_BAND, {"b": business_id, "fy": fy_of(today), "band": profile_in.turnover_band, "by": by})
    return warnings


_CARDS = text(
    "select business_id, coalesce(trade_name, legal_name, gstin, enrolment_number) as display_name,"
    " gstin, state_code from business.profiles where business_id in :ids"
).bindparams(bindparam("ids", expanding=True))


def business_card(tx: Session, business_ids: list[uuid.UUID]) -> list[BusinessCard]:
    """Name, GSTIN and state of each business the caller is an active member of, read
    under app_ro (profile_card_ro); others are simply absent. For /me and sign-in."""
    if not business_ids:
        return []
    return [
        BusinessCard(r.business_id, r.display_name, r.gstin, r.state_code)
        for r in tx.execute(_CARDS, {"ids": list(business_ids)})
    ]


def display_name(tx: Session) -> str | None:
    """The bound business's name as members see it (trade name, else legal name, else
    the GSTIN or enrolment number), read under the tenant policy. None if it has no
    profile. For invitation mails and previews, which snapshot it (LLD-2)."""
    return tx.execute(
        text("select coalesce(trade_name, legal_name, gstin, enrolment_number) from business.profiles"
             " where business_id = nullif(current_setting('app.tenant_id', true), '')::uuid")
    ).scalar()


def stock_since(tx: Session) -> datetime | None:
    """#800: when the bound business last turned stock tracking on, or None while it is off (every business starts
    off). Catalog reads it: while off no stock entry is written, and while on only entries made since count. Read
    under the tenant policy; None for a business with no profile."""
    return tx.execute(
        text("select stock_since from business.profiles"
             " where business_id = nullif(current_setting('app.tenant_id', true), '')::uuid")
    ).scalar()
