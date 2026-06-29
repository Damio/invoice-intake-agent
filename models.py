"""Pydantic schemas + the local run context shared between tools.

Design note: almost every invoice field is Optional with a default. Real invoices
skip fields; a strict schema would force the model to hallucinate or fail-and-retry,
which burns credits. A missing field should surface as a *gap* (a warning), not a crash.
"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class LineItem(BaseModel):
    sku: Optional[str] = None
    description: Optional[str] = None
    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    line_total: Optional[float] = None


class TaxLine(BaseModel):
    label: Optional[str] = None       # e.g. "HST 13% (ON)", "GST 5% + QST 9.975%"
    rate: Optional[float] = None
    amount: Optional[float] = None


class ShipTo(BaseModel):
    location: Optional[str] = None
    allocation: Optional[str] = None  # qty/items assigned to this site, if present


class InvoiceData(BaseModel):
    vendor_name: Optional[str] = None
    invoice_number: Optional[str] = None      # may only exist inside a PDF image
    invoice_date: Optional[str] = None
    due_date: Optional[str] = None
    payment_terms: Optional[str] = None
    currency: Optional[str] = None
    customer_po_number: Optional[str] = None
    subtotal: Optional[float] = None
    taxes: list[TaxLine] = Field(default_factory=list)
    total_due: Optional[float] = None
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
    invoice: Optional[InvoiceData] = None
    error: Optional[str] = None  # set by extract_invoice on failure, read by notify
