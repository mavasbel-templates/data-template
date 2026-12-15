"""Expected failures and their exit codes (bad input 2, missing 3, compliance 4)."""

from __future__ import annotations


class AppError(Exception):
    """Base of every expected failure; ``exit_code`` is the CLI exit status."""

    exit_code: int


class BadInput(AppError):
    exit_code = 2


class Missing(AppError):
    exit_code = 3


class Denied(AppError):
    """A compliance refusal; the message is the audit event, never a secret value."""

    exit_code = 4
