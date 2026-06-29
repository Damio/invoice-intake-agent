"""Tool 2's helpers: read extracted data, write the two Customer Service deliverables.

No model call happens here. Pure formatting + file writes.
"""

from __future__ import annotations

import json
import os

from models import AppContext, InvoiceData

OUTBOUND_TEXT = "outbound_email.txt"
OUTBOUND_JSON = "outbound_payload.json"


def _fmt(value) -> str:
    return "—" if value is None or value == "" else str(value)


def build_human_summary(data: InvoiceData) -> str:
    """A sectioned, human-readable summary for Customer Service.

    Duplicate-invoice warnings and extraction warnings are surfaced prominently.
    """
    lines: list[str] = []
    lines.append("INVOICE INTAKE — CUSTOMER SERVICE NOTIFICATION")
    lines.append("=" * 48)
    lines.append("")

    # Vendor / invoice identity
    lines.append(f"Vendor:        {_fmt(data.vendor_name)}")
    lines.append(f"Invoice #:     {_fmt(data.invoice_number)}")
    lines.append(f"Customer PO:   {_fmt(data.customer_po_number)}")
    lines.append("")

    # Dates & terms
    lines.append("Dates & terms")
    lines.append(f"  Invoice date: {_fmt(data.invoice_date)}")
    lines.append(f"  Due date:     {_fmt(data.due_date)}")
    lines.append(f"  Terms:        {_fmt(data.payment_terms)}")
    lines.append("")

    # Totals & tax
    currency = _fmt(data.currency)
    lines.append("Totals & tax")
    lines.append(f"  Subtotal:  {_fmt(data.subtotal)} {currency}".rstrip())
    if data.taxes:
        for tax in data.taxes:
            label = _fmt(tax.label)
            rate = "" if tax.rate is None else f" @ {tax.rate}"
            lines.append(f"  Tax:       {label}{rate}: {_fmt(tax.amount)} {currency}".rstrip())
    else:
        lines.append("  Tax:       —")
    lines.append(f"  TOTAL DUE: {_fmt(data.total_due)} {currency}".rstrip())
    lines.append("")

    # Line items
    lines.append(f"Line items ({len(data.line_items)})")
    if data.line_items:
        for item in data.line_items:
            qty = _fmt(item.quantity)
            desc = _fmt(item.description)
            sku = _fmt(item.sku)
            total = _fmt(item.line_total)
            lines.append(f"  - [{sku}] {desc} x{qty} = {total} {currency}".rstrip())
    else:
        lines.append("  —")
    lines.append("")

    # Ship-to
    lines.append(f"Ship-to ({len(data.ship_to)})")
    if data.ship_to:
        for site in data.ship_to:
            alloc = "" if not site.allocation else f" ({site.allocation})"
            lines.append(f"  - {_fmt(site.location)}{alloc}")
    else:
        lines.append("  —")
    lines.append("")

    # Notes & warnings — surfaced last and prominently.
    lines.append("Notes & warnings")
    if data.notes:
        for note in data.notes:
            lines.append(f"  * {note}")
    if data.extraction_warnings:
        for warn in data.extraction_warnings:
            lines.append(f"  ! WARNING: {warn}")
    if not data.notes and not data.extraction_warnings:
        lines.append("  —")
    lines.append("")

    return "\n".join(lines)


def build_failure_notice(ctx: AppContext, reason: str) -> str:
    """When extraction failed, CS must still be told. This is why an agent, not a script."""
    return (
        "INVOICE INTAKE — FAILURE NOTICE\n"
        "=" * 32 + "\n\n"
        "Automated extraction could not complete for the inbound invoice.\n\n"
        f"  Email: {ctx.email_path}\n"
        f"  PDF:   {ctx.pdf_path}\n"
        f"  Reason: {reason}\n\n"
        "Please review the attachment manually and process by hand.\n"
    )


def _out_path(filename: str) -> str:
    """Write outputs into the current working directory (repo root by default)."""
    return os.path.join(os.getcwd(), filename)


def write_outputs(data: InvoiceData) -> tuple[str, str]:
    summary = build_human_summary(data)
    text_path = _out_path(OUTBOUND_TEXT)
    json_path = _out_path(OUTBOUND_JSON)

    with open(text_path, "w", encoding="utf-8") as fh:
        fh.write(summary)
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(data.model_dump(), fh, indent=2, ensure_ascii=False)

    return text_path, json_path


def write_failure_notice(ctx: AppContext, reason: str) -> str:
    text_path = _out_path(OUTBOUND_TEXT)
    with open(text_path, "w", encoding="utf-8") as fh:
        fh.write(build_failure_notice(ctx, reason))
    return text_path
