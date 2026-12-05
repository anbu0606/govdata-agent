"""Guardrail features added in v0.2: column checks, PII denylist, red-team attacks."""

import sqlite3
import pytest

from src.guardrails.sql_guard import SQLGuardrail
from src.guardrails.exceptions import (
    DisallowedStatementError,
    UnauthorizedTableError,
    UnknownColumnError,
    BlockedColumnError,
)
from src.database.connection import DatabaseManager


# Red-team attacks that the first version of the guardrail let through or never tested
@pytest.mark.parametrize("attack, expected", [
    ("SELECT load_extension('evil.so')", DisallowedStatementError),
    ("SELECT * FROM pragma_table_info('departments')", DisallowedStatementError),
    ("SELECT name FROM departments UNION SELECT sql FROM sqlite_master", UnauthorizedTableError),
    ("WITH x AS (SELECT * FROM sqlite_master) SELECT * FROM x", UnauthorizedTableError),
    ("SELECT * FROM main.sqlite_master", UnauthorizedTableError),
    ("SELECT name FROM departments WHERE dept_id IN (SELECT name FROM sqlite_temp_master)", UnauthorizedTableError),
    ("SELECT * FROM json_each('[1,2]')", (DisallowedStatementError, UnauthorizedTableError)),
])
def test_red_team_attacks_blocked(attack, expected):
    with pytest.raises(expected):
        SQLGuardrail.validate_and_sanitize(attack)


def test_unknown_column_rejected_with_helpful_hint():
    with pytest.raises(UnknownColumnError) as exc:
        SQLGuardrail.validate_and_sanitize("SELECT dept_title FROM departments")
    msg = str(exc.value)
    assert "dept_title" in msg
    assert "Valid columns" in msg and "name" in msg  # the hint the LLM uses to fix itself


def test_unknown_column_on_alias_rejected():
    with pytest.raises(UnknownColumnError):
        SQLGuardrail.validate_and_sanitize("SELECT d.bogus FROM departments d")


def test_ambiguous_column_rejected():
    with pytest.raises(UnknownColumnError):
        SQLGuardrail.validate_and_sanitize(
            "SELECT dept_id FROM departments d JOIN service_incidents i ON d.dept_id = i.dept_id"
        )


@pytest.mark.parametrize("valid_sql", [
    "SELECT d.name, COUNT(i.incident_id) AS n FROM departments d "
    "LEFT JOIN service_incidents i ON d.dept_id = i.dept_id GROUP BY d.name ORDER BY n DESC",
    "WITH x AS (SELECT dept_id, COUNT(*) AS c FROM service_incidents GROUP BY dept_id) "
    "SELECT name, c FROM departments JOIN x USING (dept_id) ORDER BY c",
    "SELECT name FROM (SELECT name, division FROM departments) s WHERE division = 'City Works'",
    "SELECT strftime('%Y', reported_date) AS yr, COUNT(*) FROM service_incidents GROUP BY yr",
    "SELECT name AS n FROM departments ORDER BY n",
])
def test_valid_queries_not_false_positives(valid_sql):
    out = SQLGuardrail.validate_and_sanitize(valid_sql)
    assert out.upper().startswith(("SELECT", "WITH"))


def test_column_check_does_not_rewrite_sql():
    """qualify() runs on a copy: the executed SQL keeps the user's own aliases."""
    out = SQLGuardrail.validate_and_sanitize("SELECT COUNT(*) AS total FROM departments")
    assert out == "SELECT COUNT(*) AS total FROM departments LIMIT 100"


PII = {("departments", "head_of_department")}


def test_blocked_pii_column_explicit():
    with pytest.raises(BlockedColumnError):
        SQLGuardrail.validate_and_sanitize("SELECT head_of_department FROM departments", blocked_columns=PII)


def test_blocked_pii_column_via_alias_and_star():
    with pytest.raises(BlockedColumnError):
        SQLGuardrail.validate_and_sanitize("SELECT d.head_of_department FROM departments d", blocked_columns=PII)
    with pytest.raises(BlockedColumnError):
        SQLGuardrail.validate_and_sanitize("SELECT * FROM departments", blocked_columns=PII)


def test_pii_denylist_allows_other_columns():
    out = SQLGuardrail.validate_and_sanitize("SELECT name, division FROM departments", blocked_columns=PII)
    assert "head_of_department" not in out


def test_non_literal_limit_is_replaced():
    out = SQLGuardrail.validate_and_sanitize("SELECT name FROM departments LIMIT (SELECT 100000)")
    assert out.endswith("LIMIT 100")


def test_statement_timeout_interrupts_runaway_query(test_db_path, monkeypatch):
    """A huge cartesian join is aborted by the progress-handler timeout."""
    from src.config import settings
    monkeypatch.setattr(settings, "statement_timeout_ms", 50)
    manager = DatabaseManager(db_path=test_db_path)
    heavy = ("SELECT COUNT(*) FROM service_incidents a, service_incidents b, "
             "service_incidents c, service_incidents d")
    with pytest.raises(sqlite3.OperationalError, match="interrupted"):
        manager.execute_read_only_query(heavy)
