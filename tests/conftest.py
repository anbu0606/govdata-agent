"""Pytest configuration and shared test fixtures for GovData-Agent."""

import os
import sys
import tempfile
from pathlib import Path
import pytest
import sqlite3

# Keep test runs out of data/traces (real traces only) and never call a real LLM from tests.
os.environ["TRACES_DIR"] = tempfile.mkdtemp(prefix="govagent_test_traces_")
os.environ["GEMINI_API_KEY"] = ""
os.environ["MCP_TRANSPORT"] = "inprocess"
os.environ["LLM_RPM"] = "0"          # no pacing sleeps in unit tests
os.environ["LLM_CACHE"] = "false"

# Ensure src and project root are in sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if str(PROJECT_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "src"))

from data.seed_data import init_db, populate_seed_data
from src.database.connection import DatabaseManager
from src.database.schema_catalog import SchemaCatalog

@pytest.fixture(scope="session")
def test_db_path(tmp_path_factory) -> Path:
    """Create a temporary seeded database for testing."""
    tmp_dir = tmp_path_factory.mktemp("db_test")
    db_file = tmp_dir / "test_govdata.db"
    schema_file = PROJECT_ROOT / "data" / "schema.sql"
    
    conn = init_db(db_path=db_file, schema_path=schema_file)
    try:
        populate_seed_data(conn, seed=123)
    finally:
        conn.close()
        
    return db_file

@pytest.fixture
def test_db_manager(test_db_path: Path) -> DatabaseManager:
    """Fixture providing a DatabaseManager pointed at the test database."""
    return DatabaseManager(db_path=test_db_path)

@pytest.fixture
def test_catalog(test_db_manager: DatabaseManager) -> SchemaCatalog:
    """Fixture providing a SchemaCatalog pointed at the test database."""
    return SchemaCatalog(manager=test_db_manager)
