"""Offline tests for input validation and the graceful-failure path.

No model call, no network. These verify that missing / malformed inputs raise clean,
specific errors (so the agent can route to a failure notice) and that the failure
notice actually gets written.

Run with: uv run pytest
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import extraction
import notify
from models import AppContext

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_EMAIL = ROOT / "data" / "input" / "Email.json"


# --- load_email --------------------------------------------------------------
def test_load_email_missing_file_raises():
    with pytest.raises(FileNotFoundError):
        extraction.load_email("does/not/exist.json")


def test_load_email_malformed_json_raises(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{ not valid json", encoding="utf-8")
    with pytest.raises(ValueError):
        extraction.load_email(str(bad))


def test_load_email_parses_sample():
    text = extraction.load_email(str(SAMPLE_EMAIL))
    assert "Subject:" in text and "Body:" in text
    assert "MLHG-PO-104772" in text  # body content carried through


# --- derive_pdf_path ---------------------------------------------------------
def test_derive_pdf_path_missing_email_raises():
    with pytest.raises(FileNotFoundError):
        extraction.derive_pdf_path("does/not/exist.json")


def test_derive_pdf_path_from_sample():
    pdf = extraction.derive_pdf_path(str(SAMPLE_EMAIL))
    assert pdf.endswith("Invoice.pdf")


def test_derive_pdf_path_no_attachment_no_sibling_raises(tmp_path):
    email = tmp_path / "Email.json"
    email.write_text(json.dumps({"Message": {"Attachments": []}}), encoding="utf-8")
    with pytest.raises(FileNotFoundError):
        extraction.derive_pdf_path(str(email))


def test_derive_pdf_path_falls_back_to_sibling_pdf(tmp_path):
    # No attachment named, but a PDF sits beside the email -> use it.
    (tmp_path / "scan.pdf").write_bytes(b"%PDF-1.4 fake")
    email = tmp_path / "Email.json"
    email.write_text(json.dumps({"Message": {}}), encoding="utf-8")
    pdf = extraction.derive_pdf_path(str(email))
    assert pdf.endswith("scan.pdf")


# --- parse_pdf ---------------------------------------------------------------
def test_parse_pdf_missing_file_raises():
    with pytest.raises(FileNotFoundError):
        extraction.parse_pdf("does/not/exist.pdf")


# --- graceful failure output -------------------------------------------------
def test_write_failure_notice_creates_file_with_reason(tmp_path):
    ctx = AppContext(email_path="e.json", pdf_path="p.pdf")
    path = notify.write_failure_notice(ctx, "unreadable PDF", str(tmp_path))

    content = Path(path).read_text(encoding="utf-8")
    assert "FAILURE NOTICE" in content
    assert "unreadable PDF" in content          # the reason is surfaced
    assert "e.json" in content and "p.pdf" in content  # the offending inputs are named
