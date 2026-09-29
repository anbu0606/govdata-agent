"""Custom exceptions for SQL AST Guardrail violations."""

class SQLGuardrailError(ValueError):
    """Base exception for all SQL guardrail violations."""
    pass

class DisallowedStatementError(SQLGuardrailError):
    """Raised when query contains mutations, DDL, or forbidden expressions."""
    pass

class UnauthorizedTableError(SQLGuardrailError):
    """Raised when query references tables outside the authorized allowlist."""
    pass

class MultiStatementError(SQLGuardrailError):
    """Raised when multiple SQL statements are detected in a single payload."""
    pass

class InvalidSQLError(SQLGuardrailError):
    """Raised when SQL string fails syntax parsing."""
    pass
