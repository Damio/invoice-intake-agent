"""Pydantic schemas + the local run context shared between tools.

Design note: almost every invoice field is Optional with a default. Real invoices
skip fields; a strict schema would force the model to hallucinate or fail-and-retry,
which burns credits. A missing field should surface as a *gap* (a warning), not a crash.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from config import DEFAULT_OUTPUT_DIR


class LineItem(BaseModel):
    sku: str | None = None
    description: str | None = None
    quantity: float | None = None
    unit_price: float | None = None
    line_total: float | None = None


class TaxLine(BaseModel):
    label: str | None = None       # e.g. "HST 13% (ON)", "GST 5% + QST 9.975%"
    rate: float | None = None
    amount: float | None = None


class ShipTo(BaseModel):
    location: str | None = None
    allocation: str | None = None  # qty/items assigned to this site, if present


class InvoiceData(BaseModel):
    vendor_name: str | None = None
    invoice_number: str | None = None      # may only exist inside a PDF image
    invoice_date: str | None = None
    due_date: str | None = None
    payment_terms: str | None = None
    currency: str | None = None
    customer_po_number: str | None = None
    subtotal: float | None = None
    taxes: list[TaxLine] = Field(default_factory=list)
    total_due: float | None = None
    line_items: list[LineItem] = Field(default_factory=list)
    ship_to: list[ShipTo] = Field(default_factory=list)
    # delivery windows, receiving requirements, duplicate warnings, etc.
    notes: list[str] = Field(default_factory=list)
    # e.g. "invoice_number read from image, verify"
    extraction_warnings: list[str] = Field(default_factory=list)


class AppContext(BaseModel):
    """Local context shared between tools. Never serialized through the model.

    `invoice_number` stays Optional even though the assignment says it "must" be
    extracted: a miss should surface as a loud warning in `extraction_warnings`,
    not a stack trace. This separates "required by the business" from "required by
    the type system."
    """

    email_path: str
    pdf_path: str
    output_dir: str = DEFAULT_OUTPUT_DIR  # where notify writes the two deliverables
    invoice: InvoiceData | None = None
    error: str | None = None  # set by extract_invoice on failure, read by notify
