"""Unit and integration tests for Relational Schema, Seed Data, and Defense-in-Depth."""

import sqlite3
import pytest
from src.database.connection import DatabaseManager
from src.database.schema_catalog import SchemaCatalog

def test_tables_and_row_counts(test_db_manager: DatabaseManager, test_catalog: SchemaCatalog):
    """Verify all 4 core tables exist and have valid seed records."""
    tables = test_catalog.get_table_names()
    expected_tables = ["budget_allocations", "contractor_work_orders", "departments", "service_incidents"]
    assert sorted(tables) == sorted(expected_tables)

    for table in expected_tables:
        res = test_db_manager.execute_read_only_query(f"SELECT COUNT(*) as count FROM {table};")
        count = res["rows"][0]["count"]
        assert count > 0, f"Table {table} must have records"

def test_edge_case_zero_incident_department(test_db_manager: DatabaseManager):
    """Verify intentional edge case: DEP-COR (Corporate Services) has exactly 0 service incidents."""
    query = """
    SELECT d.dept_id, d.name, COUNT(i.incident_id) as incident_count
    FROM departments d
    LEFT JOIN service_incidents i ON d.dept_id = i.dept_id
    WHERE d.dept_id = 'DEP-COR'
    GROUP BY d.dept_id;
    """
    res = test_db_manager.execute_read_only_query(query)
    assert len(res["rows"]) == 1
    assert res["rows"][0]["incident_count"] == 0

def test_edge_case_nullable_resolution_days(test_db_manager: DatabaseManager):
    """Verify that open/in-progress incidents have NULL resolution_days (realistic edge case)."""
    query = """
    SELECT incident_id, status, resolution_days
    FROM service_incidents
    WHERE status IN ('Open', 'In Progress', 'Escalated');
    """
    res = test_db_manager.execute_read_only_query(query)
    assert len(res["rows"]) > 0
    for row in res["rows"]:
        assert row["resolution_days"] is None, "Active incidents must have NULL resolution_days"

def test_edge_case_resolved_incidents_have_days(test_db_manager: DatabaseManager):
    """Verify that resolved/closed incidents have positive integer resolution_days."""
    query = """
    SELECT incident_id, status, resolution_days
    FROM service_incidents
    WHERE status IN ('Resolved', 'Closed');
    """
    res = test_db_manager.execute_read_only_query(query)
    assert len(res["rows"]) > 0
    for row in res["rows"]:
        assert isinstance(row["resolution_days"], int)
        assert row["resolution_days"] >= 1

def test_budget_variance_calculation(test_db_manager: DatabaseManager):
    """Verify budget variance math (budget_allocated - actual_spent)."""
    query = """
    SELECT allocation_id, budget_allocated, actual_spent, variance
    FROM budget_allocations
    LIMIT 20;
    """
    res = test_db_manager.execute_read_only_query(query)
    for row in res["rows"]:
        expected_variance = round(row["budget_allocated"] - row["actual_spent"], 2)
        assert abs(row["variance"] - expected_variance) < 0.01

def test_contractor_work_orders_cost_calculation(test_db_manager: DatabaseManager):
    """Verify contractor total cost equals hours_billed * hourly_rate."""
    query = """
    SELECT work_order_id, hours_billed, hourly_rate, total_cost
    FROM contractor_work_orders
    LIMIT 20;
    """
    res = test_db_manager.execute_read_only_query(query)
    for row in res["rows"]:
        expected_cost = round(row["hours_billed"] * row["hourly_rate"], 2)
        assert abs(row["total_cost"] - expected_cost) < 0.01

def test_defense_in_depth_blocks_writes(test_db_manager: DatabaseManager):
    """Verify that read-only connection strictly denies destructive write operations."""
    destructive_queries = [
        "DELETE FROM departments WHERE dept_id='DEP-ENG';",
        "UPDATE budget_allocations SET actual_spent = 0;",
        "INSERT INTO departments (dept_id, name, division, head_of_department, budget_code, created_at) VALUES ('DEP-HCK', 'Hacked', 'Hacked', 'Hacked', 'HCK', '2026-01-01');",
        "DROP TABLE service_incidents;"
    ]

    for d_query in destructive_queries:
        with pytest.raises(sqlite3.OperationalError) as exc_info:
            test_db_manager.execute_read_only_query(d_query)
        assert "readonly" in str(exc_info.value).lower() or "read-only" in str(exc_info.value).lower()
