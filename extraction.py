"""Tool 1's heavy lifting: email + PDF -> one InvoiceData via a single model call.

Cost rules baked in:
  - Text layer is FREE (PyMuPDF, no API). Sent as cheap text tokens.
  - Only EMBEDDED images are sent to the model, never full-page renders.
  - PAGE_CAP guards a 50-page PDF: we only look at the first few pages.
  - Exactly ONE structured-output call (gpt-5-mini, vision). Structured output
    means we don't pay for reformatting retries.
"""

from __future__ import annotations

import base64
import json
import os

import pymupdf  # pymupdf
from openai import OpenAI

from models import InvoiceData

# Only the first few pages are inspected. This is the answer to "what if it's
# 50 pages?" -> bump this constant. One-line change.
PAGE_CAP = 3

# Cap how many embedded images we forward to the vision model, so a page full of
# decorative icons can't balloon the image-token bill.
MAX_IMAGES = 4

# Only the two allowed models. mini is the stronger vision model; it does the one
# image+text extraction pass.
EXTRACTION_MODEL = "gpt-5-mini"

_client: OpenAI | None = None


def _client_singleton() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI()  # reads OPENAI_API_KEY from the environment
    return _client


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
    try:
        with open(email_path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, json.JSONDecodeError):
        raise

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
                    if pix.n - pix.alpha >= 4:  # CMYK or similar
                        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
                    elif pix.alpha:
                        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
                    images.append(pix.tobytes("png"))
                    pix = None
                except Exception:
                    # A single unreadable image must not sink the whole extraction.
                    continue
    finally:
        doc.close()

    return "\n".join(text_parts), images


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

    for png_bytes in images:
        b64 = base64.b64encode(png_bytes).decode("ascii")
        content.append(
            {
                "type": "input_image",
                "image_url": f"data:image/png;base64,{b64}",
            }
        )

    client = _client_singleton()
    response = client.responses.parse(
        model=EXTRACTION_MODEL,
        input=[{"role": "user", "content": content}],
        text_format=InvoiceData,
        # Low effort: extraction is grounded by the supplied text + image, so we
        # don't need expensive reasoning. Keeps tokens down.
        reasoning={"effort": "low"},
    )

    data = response.output_parsed
    if data is None:
        # Parse refusal / empty: surface an empty-but-valid object with a warning
        # rather than crashing. The agent will still notify CS.
        data = InvoiceData(
            extraction_warnings=["model returned no parsed output"]
        )

    # Belt-and-suspenders business rule: invoice_number is business-required.
    if not data.invoice_number:
        data.extraction_warnings.append(
            "invoice_number missing after extraction — verify manually"
        )

    return data
