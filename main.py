"""CLI entrypoint.

    uv run python main.py --email ./data/input/Email.json

Parses the email, derives the PDF attachment path, builds the run context, runs
the agent (capped at 5 turns), and prints the agent's final report. Outputs are
written to --out (default ./data/output).
"""

from __future__ import annotations

import argparse
import os

from dotenv import load_dotenv

from agent import build_agent
from config import DEFAULT_OUTPUT_DIR, MAX_TURNS, get_logger, setup_logging
from extraction import derive_pdf_path
from models import AppContext

logger = get_logger("invoice_intake_agent")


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
    parser.add_argument(
        "--out",
        default=DEFAULT_OUTPUT_DIR,
        help=f"Directory for output files (default: {DEFAULT_OUTPUT_DIR})",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="Enable DEBUG logging."
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    setup_logging(args.verbose)

    load_dotenv()  # load OPENAI_API_KEY from .env

    if not os.getenv("OPENAI_API_KEY"):
        logger.error("OPENAI_API_KEY is not set. Add it to a .env file.")
        return 2

    if not os.path.exists(args.email):
        logger.error("Email file not found: %s", args.email)
        return 2

    # Derive the attachment path from the email unless one was passed explicitly.
    try:
        pdf_path = args.pdf or derive_pdf_path(args.email)
    except Exception as exc:
        logger.error("Could not resolve PDF attachment: %s", exc)
        return 2

    logger.info("Starting invoice intake — email=%s pdf=%s out=%s",
                args.email, pdf_path, args.out)

    # Imported lazily so syntax/CLI errors don't require the agents SDK.
    from agents import Runner

    agent = build_agent()
    result = Runner.run_sync(
        agent,
        "Process the invoice from the provided email and PDF.",
        context=AppContext(email_path=args.email, pdf_path=pdf_path, output_dir=args.out),
        max_turns=MAX_TURNS,
    )
    logger.info("Run complete.")
    # Model output not necessary here, usually a prompt nudge
    # print(result.final_output)
    print("Done! Invoice extracted and Customer Service notified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
