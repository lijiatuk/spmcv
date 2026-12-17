"""Enable structured application logs (uvicorn configures only its own loggers)."""
from __future__ import annotations

import logging
import os
import sys


def configure_logging() -> None:
    """Make ``spm.*`` INFO logs visible in stdout/container logs.

    uvicorn's default logging configuration only installs handlers for the
    ``uvicorn*`` loggers.  ``spm.access`` and ``spm.recognize`` are left
    uncabled, so their INFO records are dropped even though the code calls
    ``log.info(...)``.
    """
    level_name = (os.getenv("SPM_LOG_LEVEL") or "INFO").strip().upper()
    level = getattr(logging, level_name, logging.INFO)
    logger = logging.getLogger("spm")
    logger.setLevel(level)
    logger.propagate = False
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s %(message)s"
        ))
        logger.addHandler(handler)
