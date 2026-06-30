"""Central configuration — currently the single source of truth for logging.

Modules don't import `logging` directly; they call `get_logger(__name__)` so they
still get per-module named loggers (the `extraction:` / `notify:` prefixes) while
the *setup* (format, level, SDK-noise suppression) lives in one place: `setup_logging`,
called once from `main.py`.
"""

from __future__ import annotations

import logging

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
