"""Offline tests for main()'s CLI guards.

When a required input is missing, main() should exit cleanly with code 2 — not crash,
and without ever reaching the model. `load_dotenv` is stubbed so a real local .env
can't influence the result.

Run with: uv run pytest
"""

from __future__ import annotations

from pathlib import Path

import main as cli

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_EMAIL = ROOT / "data" / "input" / "Email.json"


def test_missing_api_key_returns_2(monkeypatch):
    monkeypatch.setattr(cli, "load_dotenv", lambda *a, **k: None)  # ignore any .env
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr("sys.argv", ["main.py", "--email", str(SAMPLE_EMAIL)])

    assert cli.main() == 2


def test_missing_email_file_returns_2(monkeypatch):
    monkeypatch.setattr(cli, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")  # pass the key check
    monkeypatch.setattr("sys.argv", ["main.py", "--email", "does/not/exist.json"])

    assert cli.main() == 2
