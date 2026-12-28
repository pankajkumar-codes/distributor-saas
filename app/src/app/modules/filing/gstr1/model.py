"""Supply lines in, GSTR-1 section rows out (LLD-5 §3, §5; gstr1-examples Part A).

`SupplyLine` is LLD-5 §3's view contract v1, which includes `doc_value`, the
document's total repeated on each of its lines, for the invoice and note value columns
(LLD-5 erratum [S6-1], D-043). Section rows carry portal fields [MAN1]; the
template's sheet names, list texts and fixed values (Reverse Charge N, Invoice Type,
b2cs Type OE) are the export's mapping (LLD-5 §7), not the builder's.

Credit and debit notes come in with positive amounts and `doc_kind = "credit_note"` or
`"debit_note"`; the builder applies the sign (LLD-5 §3): a credit note takes away, a debit note adds (#462). All money is Decimal, summed as stored, never re-rounded
(gstr1-examples §0); quantities keep 3 decimals (CA-3 decides the export's rounding).
"""

import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal

SourceKind = Literal["own_invoice", "own_credit_note", "own_debit_note", "marketplace_row"]
DocKind = Literal["invoice", "credit_note", "debit_note"]
NoteType = Literal["C", "D"]  # the portal's note type: C credit, D debit
SupplyClass = Literal["B2B", "B2CL", "B2CS", "CDNR", "CDNUR"]
ReturnKind = Literal["GSTR1", "IFF"]
HEADS = ("taxable_value", "igst", "cgst", "sgst", "cess")


@dataclass(frozen=True)
class SupplyLine:
    """One row of filing.v_supply_lines. `sgst` carries UTGST for a UT (LLD-4 §10)."""

    source_kind: SourceKind
    source_id: uuid.UUID
    source_ref: str  # the document number, for drill-down (GF-3)
    gstin: str
    doc_date: date
    doc_number: str
    doc_kind: DocKind
    supply_class: SupplyClass
    pos_state_code: str
    rate: Decimal
    hsn: str
    uqc: str
    quantity: Decimal
    taxable_value: Decimal
    igst: Decimal
    cgst: Decimal
    sgst: Decimal
    cess: Decimal
    doc_value: Decimal  # the document's total, on every line (LLD-5 [S6-1])
    counterparty_gstin: str | None = None
    counterparty_name: str | None = None
    return_instance_id: uuid.UUID | None = None
    return_period: str | None = None
    original_doc_number: str | None = None
    original_doc_date: date | None = None
    operator_gstin: str | None = None  # R1b
    marketplace: str | None = None  # R1b
    note_type: str | None = None  # a marketplace note: bank_offer_credit_note, bank_offer_debit_note, price_cut (D-213)


@dataclass(frozen=True)
class Amounts:
    taxable_value: Decimal = Decimal()
    igst: Decimal = Decimal()
    cgst: Decimal = Decimal()
    sgst: Decimal = Decimal()
    cess: Decimal = Decimal()

    def __add__(self, other: "Amounts") -> "Amounts":
        return Amounts(*(getattr(self, h) + getattr(other, h) for h in HEADS))

    def __neg__(self) -> "Amounts":
        return Amounts(*(-getattr(self, h) for h in HEADS))

    def __sub__(self, other: "Amounts") -> "Amounts":
        return self + -other

    def is_zero(self) -> bool:
        return all(getattr(self, h) == 0 for h in HEADS)


@dataclass(frozen=True)
class B2BRow:  # Table 4A: one row per invoice x rate
    recipient_gstin: str
    recipient_name: str | None
    invoice_number: str
    invoice_date: date
    invoice_value: Decimal
    pos_state_code: str
    rate: Decimal
    amounts: Amounts
    source_refs: tuple[str, ...]
    operator_gstin: str | None = None  # a marketplace's B2B sale carries the operator's GSTIN (M-2 "fill", #626)
    marketplace: bool = False  # the row's lines came from a marketplace report; then `operator_gstin` is needed


@dataclass(frozen=True)
class B2CLRow:  # Table 5: one row per invoice x rate
    invoice_number: str
    invoice_date: date
    invoice_value: Decimal
    pos_state_code: str
    rate: Decimal
    amounts: Amounts
    source_refs: tuple[str, ...]
    operator_gstin: str | None = None  # a marketplace's sale carries the operator's GSTIN (#626)
    marketplace: bool = False


@dataclass(frozen=True)
class B2CSRow:  # Table 7: one row per place of supply x rate (x operator for type E), net of B2CS credit notes
    pos_state_code: str
    rate: Decimal
    amounts: Amounts  # may be negative (check C-12 decides, gstr1-examples E3)
    source_refs: tuple[str, ...]
    operator_gstin: str | None = None  # a marketplace's supplies are type E, one row per operator (D-127)
    marketplace: bool = False  # the row's lines came from a marketplace report; type E needs `operator_gstin`


@dataclass(frozen=True)
class CDNRRow:  # Table 9B registered: one row per note x rate, amounts positive
    recipient_gstin: str
    recipient_name: str | None
    note_number: str
    note_date: date
    note_value: Decimal
    pos_state_code: str
    rate: Decimal
    amounts: Amounts
    original_doc_number: str | None
    original_doc_date: date | None
    source_refs: tuple[str, ...]
    note_type: NoteType = "C"

    @property
    def signed(self) -> "Amounts":
        """What the note does to the liability: a credit note takes its amounts away, a debit note adds them."""
        return -self.amounts if self.note_type == "C" else self.amounts


@dataclass(frozen=True)
class CDNURRow:  # Table 9B unregistered: notes against B2CL invoices (gstr1-examples E4)
    note_number: str
    note_date: date
    note_value: Decimal
    pos_state_code: str
    rate: Decimal
    amounts: Amounts
    original_doc_number: str | None
    original_doc_date: date | None
    source_refs: tuple[str, ...]
    note_type: NoteType = "C"
    ur_type: Literal["B2CL"] = "B2CL"

    @property
    def signed(self) -> "Amounts":
        return -self.amounts if self.note_type == "C" else self.amounts


@dataclass(frozen=True)
class HSNRow:  # Table 12, per tab: one row per HSN x UQC x rate, credit notes netted [CA]
    hsn: str
    uqc: str
    rate: Decimal
    quantity: Decimal
    amounts: Amounts
    source_refs: tuple[str, ...]


@dataclass(frozen=True)
class EcoRow:  # Table 14(a), tab "Liable to collect tax u/s 52 (TCS)": one row per e-commerce operator GSTIN (#860)
    operator_gstin: str
    amounts: Amounts  # net value and tax of the supplies made through the operator: credit notes take away, debit notes add
    source_refs: tuple[str, ...]


NilSupplyType = Literal["INTRB2B", "INTRAB2B", "INTRB2C", "INTRAB2C"]  # inter/intra-state x registered/unregistered buyer
NIL_SUPPLY_TYPES: tuple[NilSupplyType, ...] = ("INTRB2B", "INTRAB2B", "INTRB2C", "INTRAB2C")


@dataclass(frozen=True)
class NilRow:  # Table 8: nil-rated supplies (lines at a 0 rate), one row per supply type (#860)
    supply_type: NilSupplyType
    amounts: Amounts  # the nil-rated value as the taxable value (no tax); credit notes take away, debit notes add.
    source_refs: tuple[str, ...]  # Exempt and non-GST supplies are not built.


@dataclass(frozen=True)
class Gstr1Sections:
    kind: ReturnKind
    b2b: tuple[B2BRow, ...] = ()
    b2cl: tuple[B2CLRow, ...] = ()
    b2cs: tuple[B2CSRow, ...] = ()
    cdnr: tuple[CDNRRow, ...] = ()
    cdnur: tuple[CDNURRow, ...] = ()
    hsn_b2b: tuple[HSNRow, ...] = ()
    hsn_b2c: tuple[HSNRow, ...] = ()
    pending: tuple[str, ...] = field(default=())  # open items these rows rely on (none since #858)
    eco: tuple[EcoRow, ...] = ()  # Table 14: what the operators' rows in Tables 4A, 5, 7 and 9B add up to, per operator
    nil: tuple[NilRow, ...] = ()  # Table 8: lines at a 0 rate, which are in no other liability table

    @property
    def line_items(self) -> int:
        """Data rows in every section (gstr1-examples Part D's line count; Table 13 is
        added by the full build)."""
        return sum(len(s) for s in (self.b2b, self.b2cl, self.b2cs, self.cdnr, self.cdnur, self.hsn_b2b, self.hsn_b2c,
                                    self.eco, self.nil))
