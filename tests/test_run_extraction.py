"""Offline tests for the three critical branches of run_extraction.

The model call is mocked (no network, zero API spend). What we're pinning down is
the agent's decision logic around the business-critical invoice number:

  1. number found on the first pass        -> no fallback call
  2. number missing but image(s) present   -> fallback fires and recovers it
  3. number missing and no image to read   -> no fallback, loud warning

Run with: uv run pytest
"""

from __future__ import annotations

import extraction
from extraction import InvoiceData, _InvoiceNumberOnly


# --- Fakes -------------------------------------------------------------------
class _Usage:
    input_tokens = 100
    output_tokens = 20
    total_tokens = 120


class _Resp:
    def __init__(self, parsed):
        self.output_parsed = parsed
        self.usage = _Usage()


class _Responses:
    """Stand-in for client.responses; routes by the requested schema and records calls."""

    def __init__(self, main_parsed, fallback_parsed):
        self._main = main_parsed
        self._fallback = fallback_parsed
        self.calls: list[dict] = []

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        if kwargs.get("text_format") is _InvoiceNumberOnly:
            return _Resp(self._fallback)
        return _Resp(self._main)


class _Client:
    def __init__(self, main_parsed, fallback_parsed=None):
        self.responses = _Responses(main_parsed, fallback_parsed)


def _patch_client(monkeypatch, main_parsed, fallback_parsed=None) -> _Client:
    client = _Client(main_parsed, fallback_parsed)
    monkeypatch.setattr(extraction, "_client_singleton", lambda: client)
    return client


# --- Tests -------------------------------------------------------------------
def test_number_found_no_fallback(monkeypatch):
    client = _patch_client(monkeypatch, InvoiceData(invoice_number="INV-1"))

    data = extraction.run_extraction("email", "text", [b"img"])

    assert data.invoice_number == "INV-1"
    # Exactly one call — the fallback must not fire on the happy path.
    assert len(client.responses.calls) == 1


def test_missing_with_images_recovers_via_fallback(monkeypatch):
    client = _patch_client(
        monkeypatch,
        main_parsed=InvoiceData(invoice_number=None),
        fallback_parsed=_InvoiceNumberOnly(invoice_number="NBX-260126-0174"),
    )

    data = extraction.run_extraction("email", "text", [b"img"])

    assert data.invoice_number == "NBX-260126-0174"
    assert any("recovered via fallback" in w for w in data.extraction_warnings)
    # Two calls: main extraction, then the targeted fallback for the number only.
    assert len(client.responses.calls) == 2
    assert client.responses.calls[1]["text_format"] is _InvoiceNumberOnly


def test_missing_no_images_warns_without_fallback(monkeypatch):
    client = _patch_client(monkeypatch, InvoiceData(invoice_number=None))

    data = extraction.run_extraction("email", "text", [])  # no images

    assert data.invoice_number is None
    assert any("missing after extraction" in w for w in data.extraction_warnings)
    # No fallback because there were no images to read.
    assert len(client.responses.calls) == 1
