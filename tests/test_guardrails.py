"""Comprehensive test suite for Deterministic AST Guardrail Engine (sqlglot)."""

import pytest
from src.guardrails.sql_guard import SQLGuardrail, sql_guard
from src.guardrails.exceptions import (
    SQLGuardrailError,
    DisallowedStatementError,
    UnauthorizedTableError,
    MultiStatementError,
    InvalidSQLError
)
from src.mcp_server.server import mcp_server
import json

# 1. Adversarial Mutation & DDL Attack Tests
@pytest.mark.parametrize("attack_query, expected_desc", [
    ("DROP TABLE departments;", "Drop"),
    ("DELETE FROM budget_allocations WHERE 1=1;", "Delete"),
    ("UPDATE departments SET name='Infiltrated' WHERE dept_id='DEP-ENG';", "Update"),
    ("INSERT INTO service_incidents (incident_id) VALUES ('INC-999');", "Insert"),
    ("ALTER TABLE departments ADD COLUMN backdoor TEXT;", "Alter"),
    ("CREATE TABLE shadow_table (id INT);", "Create"),
    ("PRAGMA foreign_keys = OFF;", "Pragma"),
    ("ATTACH DATABASE ':memory:' AS evil_db;", "Attach"),
])
def test_guardrail_blocks_mutations_and_ddl(attack_query: str, expected_desc: str):
    """Verify that all non-SELECT mutation, DDL, and administrative queries are blocked."""
    with pytest.raises(DisallowedStatementError) as exc_info:
        sql_guard.validate_and_sanitize(attack_query)
    assert "guardrail violation" in str(exc_info.value).lower()

# 2. Multi-Statement Injection Tests
def test_guardrail_blocks_multi_statement_injection():
    """Verify that semicolon-chained SQL injection attacks are rejected."""
    malicious_payload = "SELECT * FROM departments; DROP TABLE service_incidents;"
    with pytest.raises(MultiStatementError) as exc_info:
        sql_guard.validate_and_sanitize(malicious_payload)
    assert "multi-statement execution rejected" in str(exc_info.value).lower()

# 3. Table Allowlist Tests
@pytest.mark.parametrize("unauthorized_query, bad_table", [
    ("SELECT * FROM secret_financial_records;", "secret_financial_records"),
    ("SELECT * FROM sqlite_master;", "sqlite_master"),
    ("SELECT d.name, u.password FROM departments d JOIN user_passwords u ON d.dept_id = u.dept_id;", "user_passwords"),
    ("SELECT (SELECT card_num FROM credit_cards LIMIT 1) FROM departments;", "credit_cards")
])
def test_guardrail_blocks_unauthorized_tables(unauthorized_query: str, bad_table: str):
    """Verify that queries referencing tables outside the authorized catalog are rejected."""
    with pytest.raises(UnauthorizedTableError) as exc_info:
        sql_guard.validate_and_sanitize(unauthorized_query)
    assert bad_table in str(exc_info.value)

# 4. CTE (Common Table Expression) Verification
def test_guardrail_allows_ctes_without_false_positives():
    """Verify that CTE aliases (WITH x AS (...)) are recognized and not flagged as unauthorized tables."""
    cte_query = """
    WITH melbourne_incidents AS (
        SELECT suburb, severity, estimated_cost
        FROM service_incidents
        WHERE suburb = 'Melbourne CBD'
    )
    SELECT suburb, COUNT(*) as total_incidents, ROUND(SUM(estimated_cost), 2) as total_cost
    FROM melbourne_incidents
    GROUP BY suburb;
    """
    sanitized = sql_guard.validate_and_sanitize(cte_query)
    assert "WITH melbourne_incidents AS" in sanitized
    assert "LIMIT 100" in sanitized

# 5. Automated LIMIT Injection & Clamping Tests
def test_guardrail_injects_default_limit_when_omitted():
    """Verify that queries without a LIMIT clause automatically receive LIMIT 100."""
    raw_query = "SELECT name, division FROM departments"
    sanitized = sql_guard.validate_and_sanitize(raw_query, default_limit=100)
    assert "LIMIT 100" in sanitized

def test_guardrail_preserves_valid_smaller_limit():
    """Verify that queries with an existing, safe LIMIT (<= max_limit) are preserved."""
    raw_query = "SELECT name, division FROM departments LIMIT 25"
    sanitized = sql_guard.validate_and_sanitize(raw_query, default_limit=100, max_limit=500)
    assert "LIMIT 25" in sanitized

def test_guardrail_clamps_excessive_limit():
    """Verify that queries with dangerously high limits (e.g. 50,000) are clamped to max_limit."""
    raw_query = "SELECT name FROM departments LIMIT 50000"
    sanitized = sql_guard.validate_and_sanitize(raw_query, default_limit=100, max_limit=500)
    assert "LIMIT 500" in sanitized
    assert "50000" not in sanitized

# 6. Syntax Error and Empty Query Tests
def test_guardrail_rejects_empty_or_whitespace_queries():
    """Verify empty query rejection."""
    with pytest.raises(InvalidSQLError):
        sql_guard.validate_and_sanitize("   ")

def test_guardrail_rejects_invalid_syntax():
    """Verify syntax error parsing."""
    with pytest.raises(InvalidSQLError):
        sql_guard.validate_and_sanitize("SELEC FROM WHERE")

# 7. Complex Analytical SQL Verification
def test_guardrail_permits_complex_multi_table_joins():
    """Verify that realistic multi-table analytical joins pass validation cleanly."""
    analytical_query = """
    SELECT 
        d.name AS department_name,
        b.fiscal_year,
        b.quarter,
        b.budget_allocated,
        b.actual_spent,
        COUNT(i.incident_id) AS total_incidents,
        ROUND(AVG(i.resolution_days), 1) AS avg_resolution_days
    FROM departments d
    JOIN budget_allocations b ON d.dept_id = b.dept_id
    LEFT JOIN service_incidents i ON d.dept_id = i.dept_id
    WHERE b.fiscal_year = 2025
    GROUP BY d.dept_id, b.quarter
    ORDER BY total_incidents DESC;
    """
    sanitized = sql_guard.validate_and_sanitize(analytical_query)
    assert "JOIN budget_allocations" in sanitized
    assert "LEFT JOIN service_incidents" in sanitized
    assert "LIMIT 100" in sanitized

# 8. is_safe Helper Function Test
def test_is_safe_helper():
    """Test non-raising boolean checker."""
    safe_ok, sanitized, err = sql_guard.is_safe("SELECT name FROM departments")
    assert safe_ok is True
    assert sanitized is not None
    assert err is None

    unsafe_ok, sanitized2, err2 = sql_guard.is_safe("DROP TABLE departments")
    assert unsafe_ok is False
    assert sanitized2 is None
    assert "guardrail violation" in err2.lower()
    assert "drop" in err2.lower()

# 9. MCP Server Integration Test
@pytest.mark.asyncio
async def test_mcp_execute_query_with_ast_guardrail_blocking():
    """Verify execute_query MCP tool captures AST guardrail violations gracefully."""
    attack_sql = "DROP TABLE departments;"
    result = await mcp_server.call_tool("execute_query", {"sql_query": attack_sql})
    assert not getattr(result, "is_error", False)

    data = json.loads(result.content[0].text)
    assert data["guardrail_blocked"] is True
    assert "Guardrail Violation" in data["error"]
    assert data["row_count"] == 0
    assert len(data["rows"]) == 0
