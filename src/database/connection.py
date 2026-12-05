"""Database connection management with enforced defense-in-depth read-only execution."""

import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from src.config import settings

class DatabaseManager:
    """Manages connections and safe read-only queries with telemetry."""

    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = db_path or settings.sqlite_db_path

    def get_read_only_connection(self) -> sqlite3.Connection:
        """Create a strictly read-only SQLite connection.
        
        Defense-in-depth:
        1. Opens file in URI read-only mode (?mode=ro).
        2. Sets 'PRAGMA query_only = ON;' so SQLite engine rejects any write operations.
        3. Aborts statements that run longer than STATEMENT_TIMEOUT_MS.
        """
        if not self.db_path.exists():
            raise FileNotFoundError(f"Database file not found at: {self.db_path}")

        # URI read-only mode requires absolute path with forward slashes
        uri_path = f"file:{self.db_path.as_posix()}?mode=ro"
        conn = sqlite3.connect(uri_path, uri=True, timeout=5.0)
        conn.row_factory = sqlite3.Row
        
        # Enforce SQLite engine-level read-only constraint
        conn.execute("PRAGMA query_only = ON;")
        conn.execute("PRAGMA foreign_keys = ON;")

        # 3. Statement timeout: SQLite has no built-in one, so a progress handler
        # aborts any query running longer than STATEMENT_TIMEOUT_MS (e.g. a runaway
        # cartesian join). Returning non-zero interrupts with "interrupted".
        deadline_s = settings.statement_timeout_ms / 1000.0
        started = time.perf_counter()

        def _timeout_guard() -> int:
            return 1 if (time.perf_counter() - started) > deadline_s else 0

        conn.set_progress_handler(_timeout_guard, 10_000)
        return conn

    def get_write_connection(self) -> sqlite3.Connection:
        """Create a read-write connection strictly for migrations and test fixtures."""
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def execute_read_only_query(
        self,
        query: str,
        parameters: Optional[Tuple[Any, ...]] = None,
        max_rows: int = 100
    ) -> Dict[str, Any]:
        """Execute a read-only query and return columns, records, and execution telemetry.
        
        Args:
            query: SQL SELECT query string
            parameters: Optional query parameter tuple
            max_rows: Hard cap on returned rows to prevent memory exhaustion
            
        Returns:
            Dictionary containing:
                - columns: list of column names
                - rows: list of dict records
                - row_count: number of returned records
                - truncated: boolean indicating if max_rows was reached
                - execution_time_ms: roundtrip execution time in milliseconds
        """
        start_time = time.perf_counter()
        conn = self.get_read_only_connection()  # timeout clock starts here
        cursor = conn.cursor()

        try:
            if parameters:
                cursor.execute(query, parameters)
            else:
                cursor.execute(query)

            columns = [col[0] for col in cursor.description] if cursor.description else []
            raw_rows = cursor.fetchmany(max_rows + 1)
            
            truncated = len(raw_rows) > max_rows
            returned_rows = raw_rows[:max_rows]
            
            # Convert sqlite3.Row into serializable dicts
            dict_rows: List[Dict[str, Any]] = [dict(row) for row in returned_rows]
            
            duration_ms = round((time.perf_counter() - start_time) * 1000, 2)

            return {
                "columns": columns,
                "rows": dict_rows,
                "row_count": len(dict_rows),
                "truncated": truncated,
                "execution_time_ms": duration_ms
            }
        finally:
            cursor.close()
            conn.close()

# Global default manager instance
db_manager = DatabaseManager()
