"""CLI entrypoint.

    uv run python main.py --email ./data/input/Email.json

Parses the email, derives the PDF attachment path, builds the run context, runs
the agent (capped at 5 turns), and prints the agent's final report.
"""

from __future__ import annotations

import argparse
import os
import sys

from dotenv import load_dotenv

from agent import build_agent
from extraction import derive_pdf_path
from models import AppContext


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Invoice-intake agent")
    parser.add_argument(
        "--email",
        default="./data/input/Email.json",
        help="Path to the inbound email JSON (default: ./data/input/Email.json)",
    )
    parser.add_argument(
        "--pdf",
        default=None,
        help="Optional explicit PDF path. If omitted, derived from the email's attachment.",
    )
    return parser.parse_args()


def main() -> int:
    load_dotenv()  # load OPENAI_API_KEY from .env

    if not os.getenv("OPENAI_API_KEY"):
        print("ERROR: OPENAI_API_KEY is not set. Add it to a .env file.", file=sys.stderr)
        return 2

    args = parse_args()

    if not os.path.exists(args.email):
        print(f"ERROR: email file not found: {args.email}", file=sys.stderr)
        return 2

    # Derive the attachment path from the email unless one was passed explicitly.
    try:
        pdf_path = args.pdf or derive_pdf_path(args.email)
    except Exception as exc:
        print(f"ERROR: could not resolve PDF attachment: {exc}", file=sys.stderr)
        return 2

    # Imported lazily so syntax/CLI errors don't require the agents SDK.
    from agents import Runner

    agent = build_agent()
    result = Runner.run_sync(
        agent,
        "Process the invoice from the provided email and PDF.",
        context=AppContext(email_path=args.email, pdf_path=pdf_path),
        max_turns=5,
    )
    print(result.final_output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
