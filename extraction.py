"""Tool 1's heavy lifting: email + PDF -> one InvoiceData via a single model call.

Cost rules baked in:
  - Text layer is FREE (PyMuPDF, no API). Sent as cheap text tokens.
  - Only EMBEDDED images are sent to the model, never full-page renders.
  - PAGE_CAP guards a 50-page PDF: we only look at the first few pages.
  - ONE structured-output call (gpt-5-mini, vision) on the happy path. Structured
    output means we don't pay for reformatting retries.
  - At most ONE extra targeted call, and only on the failure path: if the invoice
    number (the business-critical field) is missing, we re-ask for just that field
    from the image(s). Never fires when the first pass already found it.
"""

from __future__ import annotations

import base64
import json
import os

import pymupdf
from openai import OpenAI
from pydantic import BaseModel

from config import (
    EXTRACTION_EFFORT,
    EXTRACTION_MODEL,
    FALLBACK_EFFORT,
    MAX_IMAGES,
    PAGE_CAP,
    get_logger,
)
from models import InvoiceData

logger = get_logger(__name__)

_client: OpenAI | None = None


def _client_singleton() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI()  # reads OPENAI_API_KEY from the environment
    return _client


def _log_usage(label: str, response) -> None:
    """Log token usage for one model call.

    The vision extraction is made with the raw OpenAI client (inside a tool), so its
    cost is NOT captured by the Agents SDK's run-level usage — we read response.usage
    here directly. This is where the real spend shows up.
    """
    usage = getattr(response, "usage", None)
    if usage is None:
        return
    logger.info(
        "Tokens [%s]: %s in + %s out = %s total",
        label,
        getattr(usage, "input_tokens", "?"),
        getattr(usage, "output_tokens", "?"),
        getattr(usage, "total_tokens", "?"),
    )


def load_email(email_path: str) -> str:
    """Load the inbound email JSON and flatten it to a compact text block.

    Raises a clear, specific error if the file is missing or malformed so the
    failure costs $0 (no wasted API call).
    """
    if not os.path.exists(email_path):
        raise FileNotFoundError(f"Email file not found: {email_path}")

    try:
        with open(email_path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Email JSON is malformed ({email_path}): {exc}") from exc

    # The sample is Microsoft Graph shaped: {"Message": {...}}. Be tolerant of
    # either the wrapped or unwrapped form.
    msg = raw.get("Message", raw)

    subject = msg.get("Subject", "")
    body = msg.get("Body", {})
    body_text = body.get("Content", "") if isinstance(body, dict) else str(body)
    sender = (
        msg.get("From", {})
        .get("EmailAddress", {})
        .get("Address", "")
        if isinstance(msg.get("From"), dict)
        else ""
    )

    return (
        f"Subject: {subject}\n"
        f"From: {sender}\n"
        f"Body:\n{body_text}"
    ).strip()


def derive_pdf_path(email_path: str) -> str:
    """Derive the attachment path from the email.

    The sample email carries the attachment by NAME (ContentBytes is null), so we
    resolve it as a sibling file next to the email JSON. Falls back to the email's
    own directory.
    """
    with open(email_path, "r", encoding="utf-8") as fh:
        raw = json.load(fh)

    msg = raw.get("Message", raw)
    attachments = msg.get("Attachments", []) or []
    pdf_name = None
    for att in attachments:
        name = att.get("Name", "")
        if name.lower().endswith(".pdf"):
            pdf_name = name
            break

    base_dir = os.path.dirname(os.path.abspath(email_path))
    if pdf_name:
        return os.path.join(base_dir, pdf_name)
    # Fallback: any single PDF sitting next to the email.
    for fname in os.listdir(base_dir):
        if fname.lower().endswith(".pdf"):
            return os.path.join(base_dir, fname)
    raise FileNotFoundError(
        f"No PDF attachment referenced in email and none found beside {email_path}"
    )


def parse_pdf(pdf_path: str) -> tuple[str, list[bytes]]:
    """Return (text_layer, embedded_images) from the first PAGE_CAP pages.

    text_layer: concatenated text (free, no API).
    images:     raw bytes of embedded raster images (carry invoice-number-in-logo).
    """
    if not os.path.exists(pdf_path):
        raise FileNotFoundError(f"PDF attachment not found: {pdf_path}")

    text_parts: list[str] = []
    images: list[bytes] = []

    doc = pymupdf.open(pdf_path)
    try:
        page_count = min(doc.page_count, PAGE_CAP)
        for page_index in range(page_count):
            page = doc[page_index]
            text_parts.append(page.get_text())

            for img in page.get_images(full=True):
                if len(images) >= MAX_IMAGES:
                    break
                xref = img[0]
                try:
                    pix = pymupdf.Pixmap(doc, xref)
                    # Normalize to RGB PNG (drop alpha / CMYK the API can't read).
                    if pix.alpha or pix.n - pix.alpha >= 4:
                        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
                    images.append(pix.tobytes("png"))
                except Exception:
                    # A single unreadable image must not sink the whole extraction.
                    continue
    finally:
        doc.close()

    text_layer = "\n".join(text_parts)
    logger.info(
        "Parsed PDF: %d page(s) read (cap %d), %d embedded image(s), %d text chars",
        page_count,
        PAGE_CAP,
        len(images),
        len(text_layer),
    )
    return text_layer, images


def _image_blocks(images: list[bytes]) -> list[dict]:
    blocks: list[dict] = []
    for png_bytes in images:
        b64 = base64.b64encode(png_bytes).decode("ascii")
        blocks.append(
            {"type": "input_image", "image_url": f"data:image/png;base64,{b64}"}
        )
    return blocks


class _InvoiceNumberOnly(BaseModel):
    """Tiny schema for the targeted fallback — just the one business-critical field."""

    invoice_number: str | None = None


def reask_invoice_number(images: list[bytes]) -> str | None:
    """Failure-path ONLY: one cheap, narrow gpt-5-mini call for just the invoice number.

    Fires solely when the main extraction returned no invoice_number AND we have
    image(s) to read. Sends only the images + a one-line instruction (no text layer),
    so it's the cheapest possible recovery. Never runs on the happy path.
    """
    content: list[dict] = [
        {
            "type": "input_text",
            "text": (
                "Find ONLY the invoice number on this invoice. It is often inside an "
                "image/summary block (e.g. next to a label like 'Invoice Number'). "
                "Return just the invoice number string, or null if you truly cannot "
                "find one."
            ),
        }
    ]
    content.extend(_image_blocks(images))

    try:
        client = _client_singleton()
        response = client.responses.parse(
            model=EXTRACTION_MODEL,
            input=[{"role": "user", "content": content}],
            text_format=_InvoiceNumberOnly,
            # Same model, harder thinking — cheap on a tiny prompt, failure-path only.
            reasoning={"effort": FALLBACK_EFFORT},
        )
        _log_usage("fallback", response)
        parsed = response.output_parsed
        return parsed.invoice_number if parsed else None
    except Exception:
        # A failed recovery should not crash the run; we'll just keep the warning.
        return None


def run_extraction(email_text: str, text_layer: str, images: list[bytes]) -> InvoiceData:
    """The ONE model call. Text + embedded images -> validated InvoiceData.

    Uses the Responses API structured-output parse with text_format=InvoiceData so
    the result is schema-valid in a single pass (no reformatting loop).
    """
    content: list[dict] = [
        {
            "type": "input_text",
            "text": (
                "You are an invoice-intake extractor. Extract the invoice into the "
                "given schema. Some key fields (e.g. invoice number, dates, total) "
                "may appear ONLY inside the attached image(s), not in the text. Read "
                "the image(s) carefully for those. Capture per-jurisdiction taxes, "
                "line items, and ship-to allocations. Put delivery windows / "
                "receiving requirements / duplicate-invoice flags in `notes`. If a "
                "field is genuinely absent, leave it null rather than guessing. When "
                "you read a value from an image, add a short note to "
                "`extraction_warnings` (e.g. 'invoice_number read from image, verify').\n\n"
                f"--- INBOUND EMAIL ---\n{email_text}\n\n"
                f"--- PDF TEXT LAYER ---\n{text_layer}"
            ),
        }
    ]

    content.extend(_image_blocks(images))

    logger.info(
        "Calling %s (vision) — 1 text block + %d image(s), effort=%s",
        EXTRACTION_MODEL,
        len(images),
        EXTRACTION_EFFORT,
    )
    client = _client_singleton()
    response = client.responses.parse(
        model=EXTRACTION_MODEL,
        input=[{"role": "user", "content": content}],
        text_format=InvoiceData,
        # Low effort: extraction is grounded by the supplied text + image, so we
        # don't need expensive reasoning. Keeps tokens down.
        reasoning={"effort": EXTRACTION_EFFORT},
    )
    _log_usage("extraction", response)

    data = response.output_parsed
    if data is None:
        # Parse refusal / empty: surface an empty-but-valid object with a warning
        # rather than crashing. The agent will still notify CS.
        data = InvoiceData(
            extraction_warnings=["model returned no parsed output"]
        )

    # Business rule: invoice_number is the one field that really matters. If the
    # main pass missed it but we have image(s) to read, spend a targeted
    # call to recover it. This never fires on the happy path.
    if not data.invoice_number and images:
        logger.warning(
            "invoice_number missing from main pass — firing targeted fallback "
            "(%s, effort=%s, %d image(s))",
            EXTRACTION_MODEL,
            FALLBACK_EFFORT,
            len(images),
        )
        recovered = reask_invoice_number(images)
        if recovered:
            data.invoice_number = recovered
            data.extraction_warnings.append(
                "invoice_number recovered via fallback call, verify"
            )
            logger.info("Fallback recovered invoice_number=%s", recovered)
        else:
            logger.warning("Fallback could not recover invoice_number")

    # Still missing after the fallback (or no images to read): warn loudly.
    if not data.invoice_number:
        data.extraction_warnings.append(
            "invoice_number missing after extraction — verify manually"
        )

    return data
