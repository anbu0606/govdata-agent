"""Deterministic AST guardrail for LLM-generated SQL, built on sqlglot.

The LLM is never trusted to write safe SQL. Every query is parsed into an
abstract syntax tree (AST) and checked by code, the same way every time:

  1. Parse              bad syntax                      -> InvalidSQLError
  2. One statement      "SELECT 1; DROP TABLE x"        -> MultiStatementError
  3. Root is SELECT     INSERT / UPDATE / PRAGMA ...    -> DisallowedStatementError
  4. Scan whole tree    a write hidden in a subquery    -> DisallowedStatementError
     Functions          load_extension(), pragma_*()     -> DisallowedStatementError
  5. Table allowlist    sqlite_master, unknown tables   -> UnauthorizedTableError
  6. Column check       made-up or ambiguous columns    -> UnknownColumnError
     PII denylist       BLOCKED_COLUMNS                 -> BlockedColumnError
  7. Row limit          add LIMIT 100, clamp to 500
  8. Regenerate clean SQL from the tree
"""

import logging
from typing import Dict, Optional, Set, Tuple

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError, OptimizeError
from sqlglot.optimizer.qualify import qualify

from src.config import settings
from src.guardrails.exceptions import (
    SQLGuardrailError,
    DisallowedStatementError,
    UnauthorizedTableError,
    MultiStatementError,
    InvalidSQLError,
    UnknownColumnError,
    BlockedColumnError,
)

logger = logging.getLogger(__name__)

# {"table": {"column": "TYPE", ...}, ...}
SchemaDict = Dict[str, Dict[str, str]]


class SQLGuardrail:
    """Deterministic AST safety inspection and sanitization engine."""

    DEFAULT_ALLOWED_TABLES: Set[str] = {
        "departments",
        "budget_allocations",
        "service_incidents",
        "contractor_work_orders",
    }

    # Forbidden DDL, DML and administrative operations, anywhere in the tree.
    FORBIDDEN_EXPRESSIONS: Tuple[type, ...] = (
        exp.Insert,
        exp.Update,
        exp.Delete,
        exp.Drop,
        exp.Alter,
        exp.Create,
        exp.Command,
        exp.TruncateTable,
        exp.Pragma,
        exp.Attach,
        exp.Detach,
        exp.Copy,
        exp.Transaction,
        exp.Commit,
        exp.Rollback,
    )

    # SQLite functions that touch the file system, load native code or read
    # internal metadata. Found by red-teaming the guardrail with extra attacks.
    FORBIDDEN_FUNCTIONS: Set[str] = {
        "load_extension", "readfile", "writefile", "edit", "fts3_tokenizer",
        "zipfile", "sqlar_compress", "sqlar_uncompress", "sqlite_offset",
    }

    _schema_cache: Optional[SchemaDict] = None

    @classmethod
    def load_schema(cls, refresh: bool = False) -> Optional[SchemaDict]:
        """Read table -> column types from the live database (cached).

        Returns None if the database cannot be read; the column check is then skipped
        and SQLite itself still rejects unknown columns at execution time.
        """
        if cls._schema_cache is not None and not refresh:
            return cls._schema_cache
        try:
            from src.database.schema_catalog import catalog  # lazy: avoids import cycles
            full = catalog.get_full_schema()
            cls._schema_cache = {
                name.lower(): {c["name"].lower(): (c["type"] or "TEXT") for c in info["columns"]}
                for name, info in full["tables"].items()
            }
        except Exception as exc:  # pragma: no cover - only when the DB is missing
            logger.warning(f"Guardrail could not load schema for column checks: {exc}")
            cls._schema_cache = None
        return cls._schema_cache

    @classmethod
    def _check_columns(
        cls,
        stmt: exp.Expression,
        schema: SchemaDict,
        blocked: Set[Tuple[str, str]],
        dialect: str,
    ) -> None:
        """Resolve every column against the schema; enforce the PII denylist.

        sqlglot's qualify() works out which table each column belongs to, handling
        aliases, joins, CTEs, subqueries and SELECT * expansion. It runs on a copy,
        so the SQL that is finally executed is unchanged.
        """
        try:
            qualified = qualify(
                stmt.copy(),
                schema=schema,
                dialect=dialect,
                validate_qualify_columns=True,
                quote_identifiers=False,
            )
        except OptimizeError as exc:
            msg = str(exc)
            tables_used = sorted({t.name.lower() for t in stmt.find_all(exp.Table) if t.name.lower() in schema})
            hints = "; ".join(f"{t}({', '.join(schema[t])})" for t in tables_used)
            raise UnknownColumnError(
                f"Guardrail Violation: {msg}. The column does not exist or is ambiguous "
                f"(prefix it with a table alias). Valid columns: {hints}"
            ) from exc

        if not blocked:
            return
        alias_to_table = {
            t.alias_or_name.lower(): t.name.lower() for t in qualified.find_all(exp.Table)
        }
        for col in qualified.find_all(exp.Column):
            real_table = alias_to_table.get((col.table or "").lower())
            if real_table and (real_table, col.name.lower()) in blocked:
                raise BlockedColumnError(
                    f"Guardrail Violation: column '{real_table}.{col.name}' is restricted (PII) "
                    "and cannot be read. Do not use SELECT * on this table; list allowed columns."
                )

    @classmethod
    def validate_and_sanitize(
        cls,
        raw_sql: str,
        allowed_tables: Optional[Set[str]] = None,
        default_limit: Optional[int] = None,
        max_limit: Optional[int] = None,
        dialect: str = "sqlite",
        schema: Optional[SchemaDict] = None,
        check_columns: bool = True,
        blocked_columns: Optional[Set[Tuple[str, str]]] = None,
    ) -> str:
        """Parse, validate and bound a SQL string. Returns the sanitized SQL or raises."""
        if not raw_sql or not raw_sql.strip():
            raise InvalidSQLError("SQL query string cannot be empty.")

        tables_allowlist = {t.lower() for t in (allowed_tables or cls.DEFAULT_ALLOWED_TABLES)}
        def_limit = default_limit or settings.default_sql_limit
        maximum_limit = max_limit or settings.max_sql_limit
        blocked = blocked_columns if blocked_columns is not None else settings.blocked_column_set

        # Step 1: parse into AST expressions
        try:
            statements = sqlglot.parse(raw_sql.strip(), read=dialect)
        except ParseError as exc:
            raise InvalidSQLError(f"Invalid SQL syntax: {str(exc)}") from exc
        except Exception as exc:
            raise InvalidSQLError(f"SQL parsing failed: {str(exc)}") from exc

        statements = [s for s in statements if s is not None]
        if not statements:
            raise InvalidSQLError("No executable SQL statements found.")

        # Step 2: single statement only (blocks stacked-query injection)
        if len(statements) > 1:
            raise MultiStatementError(
                f"Multi-statement execution rejected ({len(statements)} statements detected). "
                "Only single read-only queries are permitted."
            )
        stmt = statements[0]

        # Step 3: root must be a read-only query
        if not isinstance(stmt, (exp.Select, exp.Union)):
            root_op = stmt.key.upper() if hasattr(stmt, "key") else type(stmt).__name__
            raise DisallowedStatementError(
                f"Guardrail Violation: Only read-only SELECT queries are permitted. Detected: '{root_op}'."
            )

        # Step 4: scan the whole tree for forbidden nodes
        for forbidden_cls in cls.FORBIDDEN_EXPRESSIONS:
            if any(True for _ in stmt.find_all(forbidden_cls)):
                raise DisallowedStatementError(
                    f"Guardrail Violation: Prohibited operation '{forbidden_cls.__name__}' detected in query tree."
                )

        # Step 4b: forbidden functions (file access, native code, pragma_* functions)
        for func in stmt.find_all(exp.Func):
            fname = (func.name if isinstance(func, exp.Anonymous) else func.sql_name()).lower()
            if fname in cls.FORBIDDEN_FUNCTIONS or fname.startswith("pragma_"):
                raise DisallowedStatementError(
                    f"Guardrail Violation: Function '{fname}' is not permitted."
                )

        # Step 5: table allowlist (CTE names are not physical tables)
        cte_aliases = {c.alias_or_name.lower() for c in stmt.find_all(exp.CTE) if c.alias_or_name}
        for table_node in stmt.find_all(exp.Table):
            if not isinstance(table_node.this, exp.Identifier):
                # FROM pragma_table_info('x'), FROM json_each(...): table-valued functions
                raise UnauthorizedTableError(
                    f"Guardrail Violation: Table-valued function '{table_node.sql(dialect=dialect)}' is not permitted."
                )
            tbl_name = table_node.name.lower() if table_node.name else ""
            if not tbl_name or tbl_name in cte_aliases:
                continue
            if table_node.args.get("db") or table_node.args.get("catalog"):
                # e.g. other_db.departments via ATTACH, or main.sqlite_master
                raise UnauthorizedTableError(
                    f"Guardrail Violation: Schema-qualified table '{table_node.sql(dialect=dialect)}' is not permitted."
                )
            if tbl_name not in tables_allowlist:
                raise UnauthorizedTableError(
                    f"Guardrail Violation: Unauthorized table '{tbl_name}'. "
                    f"Permitted tables: {sorted(tables_allowlist)}"
                )

        # Step 6: column existence + PII denylist
        if check_columns:
            col_schema = schema if schema is not None else cls.load_schema()
            if col_schema:
                col_schema = {t: c for t, c in col_schema.items() if t in tables_allowlist}
                cls._check_columns(stmt, col_schema, blocked, dialect)

        # Step 7: enforce and clamp LIMIT
        limit_node = stmt.args.get("limit")
        if limit_node is None:
            stmt = stmt.limit(def_limit)
        else:
            try:
                limit_expr = limit_node.expression
                if isinstance(limit_expr, exp.Literal) and limit_expr.is_int:
                    current_limit = int(limit_expr.this)
                    if current_limit > maximum_limit:
                        stmt.set("limit", exp.Limit(expression=exp.Literal.number(maximum_limit)))
                    elif current_limit <= 0:
                        stmt.set("limit", exp.Limit(expression=exp.Literal.number(def_limit)))
                else:
                    # LIMIT (SELECT ...) or LIMIT x+1: not a plain number, replace it
                    stmt.set("limit", exp.Limit(expression=exp.Literal.number(def_limit)))
            except Exception:
                stmt.set("limit", exp.Limit(expression=exp.Literal.number(def_limit)))

        # Step 8: regenerate clean SQL from the tree
        return stmt.sql(dialect=dialect)

    @classmethod
    def is_safe(
        cls,
        raw_sql: str,
        allowed_tables: Optional[Set[str]] = None,
    ) -> Tuple[bool, Optional[str], Optional[str]]:
        """Non-raising check: (is_safe, sanitized_sql_or_none, violation_message_or_none)."""
        try:
            sanitized = cls.validate_and_sanitize(raw_sql, allowed_tables=allowed_tables)
            return True, sanitized, None
        except SQLGuardrailError as exc:
            return False, None, str(exc)
        except Exception as exc:
            return False, None, f"Unexpected guardrail error: {str(exc)}"


sql_guard = SQLGuardrail()
