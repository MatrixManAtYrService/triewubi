from __future__ import annotations

import logging
import os

import structlog


def setup_file_logging(path: str) -> None:
    """Configure structlog to write JSON lines to a file. Deletes the file first."""
    if os.path.exists(path):
        os.remove(path)

    handler = logging.FileHandler(path, mode="a")
    handler.setLevel(logging.DEBUG)

    formatter = structlog.stdlib.ProcessorFormatter(
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.JSONRenderer(),
        ],
    )
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)

    _configure_structlog()


def setup_stderr_logging() -> None:
    """Configure structlog to write human-readable output to stderr."""
    handler = logging.StreamHandler()
    handler.setLevel(logging.DEBUG)

    formatter = structlog.stdlib.ProcessorFormatter(
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.dev.ConsoleRenderer(),
        ],
    )
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)

    _configure_structlog()


def _configure_structlog() -> None:
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
    )


# Silence by default — no output unless setup_*_logging() is called.
structlog.configure(
    wrapper_class=structlog.stdlib.BoundLogger,
    logger_factory=structlog.stdlib.LoggerFactory(),
)
logging.basicConfig(handlers=[logging.NullHandler()], level=logging.CRITICAL)
