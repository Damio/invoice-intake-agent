"""Central configuration: the project's tuning knobs + logging setup.

Everything you'd plausibly change without touching logic lives here — model names,
cost guards, reasoning effort, the run-turn cap, and the default output directory.
Behaviour/content (the extraction prompt, the agent instructions) deliberately stays
next to the code that uses it, to avoid indirection.
"""

from __future__ import annotations

import logging

# --- Models (only gpt-5-nano and gpt-5-mini are allowed) ---------------------
# nano is a cheap, reliable orchestrator; mini is the stronger vision model that
# does the one image+text extraction pass.
ORCHESTRATOR_MODEL = "gpt-5-nano"
EXTRACTION_MODEL = "gpt-5-mini"

# --- Reasoning effort (the cost/quality dial) --------------------------------
# Orchestrator just routes; extraction is grounded by the supplied text+image, so
# both run low. The fallback re-ask runs high because its prompt is tiny (one image,
# one line) — more thinking is cheap there, and it only fires on the failure path.
ORCHESTRATOR_EFFORT = "low"
EXTRACTION_EFFORT = "low"
FALLBACK_EFFORT = "high"

# --- Cost guards -------------------------------------------------------------
# Inspect at most the first PAGE_CAP pages — the answer to "what if it's 50 pages?".
PAGE_CAP = 3
# Cap embedded images forwarded to the vision model so a page of decorative icons
# can't balloon the image-token bill.
MAX_IMAGES = 4
# Hard ceiling on agent turns: extract -> notify -> done.
MAX_TURNS = 5

# --- Output ------------------------------------------------------------------
DEFAULT_OUTPUT_DIR = "./data/output"

# --- Logging -----------------------------------------------------------------
# Third-party SDKs that are chatty at INFO/DEBUG. We pin them to WARNING so our own
# milestone logs stay readable even with --verbose.
_NOISY_LIBS = ("openai", "httpx", "httpcore", "agents")


def setup_logging(verbose: bool = False) -> None:
    """Configure console logging once, at process start. INFO by default, DEBUG if verbose."""
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    for name in _NOISY_LIBS:
        logging.getLogger(name).setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    """Return a module-named logger. Use as `logger = get_logger(__name__)`."""
    return logging.getLogger(name)
