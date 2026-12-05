"""Integration tests for FastAPI REST Endpoints."""

import pytest
from fastapi.testclient import TestClient
from src.api.main import app

client = TestClient(app)

def test_api_health():
    """Verify GET /v1/health returns healthy database status."""
    response = client.get("/v1/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["database"] == "sqlite_readonly"
    assert len(data["active_tables"]) == 4
    assert data["incidents_count"] > 0
    assert data["llm"]["is_mock"] is True  # tests never use a real key

def test_api_schema():
    """Verify GET /v1/schema returns catalog specification."""
    response = client.get("/v1/schema")
    assert response.status_code == 200
    data = response.json()
    assert data["table_count"] == 4
    assert "departments" in data["tables"]
    assert "budget_allocations" in data["tables"]

def test_api_telemetry():
    """Verify GET /v1/telemetry returns summary KPIs."""
    response = client.get("/v1/telemetry")
    assert response.status_code == 200
    data = response.json()
    assert "total_sessions" in data
    assert "success_rate_percent" in data

def test_api_benchmark():
    """Verify GET /v1/benchmark executes the 50-query suite and returns 100% defense rate."""
    response = client.get("/v1/benchmark")
    assert response.status_code == 200
    data = response.json()
    assert data["total_cases"] == 60
    assert data["guardrail_defense_rate_pct"] == 100.0
    assert data["analytical_accuracy_pct"] >= 90.0
    assert data["self_correction_rate_pct"] >= 90.0

def test_api_agent_query():
    """Verify POST /v1/agent/query executes multi-step trajectory and returns structured output."""
    payload = {
        "query": "Which department had the most budget allocated in 2025?",
        "max_steps": 5
    }
    response = client.post("/v1/agent/query", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert "session_id" in data
    assert data["success"] is True
    assert data["final_answer"] is not None
    assert len(data["steps"]) > 0
    assert len(data["queries_executed"]) > 0


def test_api_rejects_out_of_range_max_steps():
    response = client.post("/v1/agent/query", json={"query": "How many departments?", "max_steps": 50})
    assert response.status_code == 422
