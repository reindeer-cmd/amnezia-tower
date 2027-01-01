"""Domain errors shared across all application layers."""
from __future__ import annotations


class AppError(Exception):
    """Expected application error with an HTTP status code."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = int(status)


# Backward-compatible name used throughout the operation adapters.
ManagementError = AppError

__all__ = ["AppError", "ManagementError"]
