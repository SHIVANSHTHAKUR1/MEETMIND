"""Logging setup for the application."""

import logging


def setup_logging(level: int = logging.INFO) -> None:
    """Configure safe, standard-library logging for the service."""

    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
