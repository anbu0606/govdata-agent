"""Typed exceptions for SQL AST guardrail violations.

Each violation has its own class so callers (and tests) can tell exactly which
rule fired, and the error text can be fed back to the LLM for self-correction.
"""


class SQLGuardrailError(ValueError):
    """Base exception for all SQL guardrail violations."""


class DisallowedStatementError(SQLGuardrailError):
    """Query contains mutations, DDL, or other forbidden expressions."""


class UnauthorizedTableError(SQLGuardrailError):
    """Query references a table outside the authorized allowlist."""


class MultiStatementError(SQLGuardrailError):
    """More than one SQL statement in a single payload (stacked queries)."""


class InvalidSQLError(SQLGuardrailError):
    """SQL string fails syntax parsing."""


class UnknownColumnError(SQLGuardrailError):
    """Query references a column that does not exist (or is ambiguous)."""


class BlockedColumnError(SQLGuardrailError):
    """Query reads a column on the PII denylist (BLOCKED_COLUMNS)."""
