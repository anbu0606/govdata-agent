"""Schema Catalog and Introspection with Enterprise Business Context."""

import sqlite3
from typing import Any, Dict, List, Optional
from src.database.connection import DatabaseManager, db_manager

# Business context annotations to guide LLM Text-to-SQL reasoning
TABLE_DESCRIPTIONS = {
    "departments": (
        "Municipal departments and operational divisions (e.g. Infrastructure, Parks, Waste, "
        "Transport, Stormwater, Corporate Services). Join key: dept_id."
    ),
    "budget_allocations": (
        "Quarterly budget allocations vs actual spent by department and fiscal year (2024 to 2026). "
        "variance = budget_allocated - actual_spent (positive variance = underspend/surplus, "
        "negative variance = overspend/deficit). Status: Approved, Pending Review, Revised."
    ),
    "service_incidents": (
        "Municipal service requests and infrastructure incidents across suburbs (Melbourne CBD, "
        "Carlton, Richmond, Southbank, Docklands, etc.). Severity: Low, Medium, High, Critical. "
        "Status: Open, In Progress, Resolved, Closed, Escalated. "
        "resolution_days is NULL for active/unresolved incidents. Join key: incident_id, dept_id."
    ),
    "contractor_work_orders": (
        "Procurement work orders issued to commercial contractors to resolve incidents. "
        "Contains hours_billed, hourly_rate, total_cost, completion_date (NULL if ongoing), "
        "and quality_score (1 to 5). Join key: work_order_id, incident_id."
    )
}

COLUMN_DESCRIPTIONS = {
    ("departments", "dept_id"): "Unique identifier for department (e.g., 'DEP-ENG', 'DEP-ENV')",
    ("departments", "division"): "High-level municipal division ('City Works', 'City Operations', etc.)",
    ("budget_allocations", "variance"): "Calculated as (budget_allocated - actual_spent). Positive = surplus, Negative = deficit",
    ("service_incidents", "resolution_days"): "Days taken to resolve. Crucial: NULL indicates incident is still open/in progress",
    ("service_incidents", "severity"): "Categorical severity: 'Low', 'Medium', 'High', 'Critical'",
    ("contractor_work_orders", "quality_score"): "Post-completion inspection score (1 to 5). NULL if work order is ongoing"
}

class SchemaCatalog:
    """Introspects and formats relational database schemas with semantic metadata."""

    def __init__(self, manager: DatabaseManager = db_manager):
        self.manager = manager

    def get_table_names(self) -> List[str]:
        """Fetch list of user tables in the database."""
        conn = self.manager.get_read_only_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name;"
            )
            return [row["name"] for row in cursor.fetchall()]
        finally:
            cursor.close()
            conn.close()

    def get_table_schema(self, table_name: str) -> Dict[str, Any]:
        """Fetch detailed schema for a specific table including columns and foreign keys."""
        conn = self.manager.get_read_only_connection()
        cursor = conn.cursor()
        try:
            # Columns metadata: cid, name, type, notnull, dflt_value, pk
            cursor.execute(f"PRAGMA table_info({table_name});")
            cols_info = cursor.fetchall()

            columns = []
            for col in cols_info:
                col_name = col["name"]
                desc = COLUMN_DESCRIPTIONS.get((table_name, col_name), "")
                columns.append({
                    "name": col_name,
                    "type": col["type"],
                    "nullable": not bool(col["notnull"]),
                    "is_primary_key": bool(col["pk"]),
                    "description": desc
                })

            # Foreign keys: id, seq, table, from, to, on_update, on_delete, match
            cursor.execute(f"PRAGMA foreign_key_list({table_name});")
            fk_info = cursor.fetchall()
            foreign_keys = [
                {
                    "from_column": fk["from"],
                    "target_table": fk["table"],
                    "target_column": fk["to"]
                }
                for fk in fk_info
            ]

            # Approximate row count
            cursor.execute(f"SELECT COUNT(*) as count FROM {table_name};")
            row_count = cursor.fetchone()["count"]

            return {
                "table_name": table_name,
                "description": TABLE_DESCRIPTIONS.get(table_name, ""),
                "row_count": row_count,
                "columns": columns,
                "foreign_keys": foreign_keys
            }
        finally:
            cursor.close()
            conn.close()

    def get_full_schema(self) -> Dict[str, Any]:
        """Retrieve full catalog across all tables."""
        tables = self.get_table_names()
        return {
            "database_type": "sqlite",
            "table_count": len(tables),
            "tables": {t: self.get_table_schema(t) for t in tables}
        }

    def format_schema_markdown(self) -> str:
        """Format full database catalog into an LLM-optimized Markdown context string."""
        catalog = self.get_full_schema()
        lines = [
            "# Municipal Database Schema Context",
            "Use this schema to construct accurate, read-only SQL queries.",
            ""
        ]

        for tbl_name, tbl_info in catalog["tables"].items():
            lines.append(f"## Table: `{tbl_name}` ({tbl_info['row_count']} rows)")
            if tbl_info["description"]:
                lines.append(f"**Business Context:** {tbl_info['description']}")
            lines.append("")
            lines.append("| Column | Type | Constraints | Description |")
            lines.append("| --- | --- | --- | --- |")
            for col in tbl_info["columns"]:
                pk_badge = " [PK]" if col["is_primary_key"] else ""
                null_badge = " NOT NULL" if not col["nullable"] else ""
                constraints = f"{pk_badge}{null_badge}".strip() or "None"
                lines.append(f"| `{col['name']}` | `{col['type']}` | {constraints} | {col['description']} |")

            if tbl_info["foreign_keys"]:
                lines.append("")
                lines.append("**Foreign Key Relationships:**")
                for fk in tbl_info["foreign_keys"]:
                    lines.append(f"- `{fk['from_column']}` $\\rightarrow$ `{fk['target_table']}.{fk['target_column']}`")
            lines.append("")

        return "\n".join(lines)

    def describe_table(self, table_name: str, sample_limit: int = 3) -> Dict[str, Any]:
        """Get schema, sample records, and distinct categorical values for a table."""
        tables = self.get_table_names()
        if table_name not in tables:
            raise ValueError(f"Table '{table_name}' does not exist. Available tables: {tables}")

        schema = self.get_table_schema(table_name)
        
        # Sample rows
        sample_res = self.manager.execute_read_only_query(
            f"SELECT * FROM {table_name} LIMIT {sample_limit};"
        )

        # Categorical distinct values for key fields to prevent hallucinated filters
        distinct_samples = {}
        categorical_candidates = {
            "departments": ["division"],
            "budget_allocations": ["fiscal_year", "quarter", "status"],
            "service_incidents": ["category", "suburb", "severity", "status"],
            "contractor_work_orders": ["contractor_name"]
        }.get(table_name, [])

        conn = self.manager.get_read_only_connection()
        cursor = conn.cursor()
        try:
            for cat_col in categorical_candidates:
                cursor.execute(f"SELECT DISTINCT {cat_col} FROM {table_name} WHERE {cat_col} IS NOT NULL LIMIT 10;")
                distinct_samples[cat_col] = [row[0] for row in cursor.fetchall()]
        finally:
            cursor.close()
            conn.close()

        return {
            "table_name": table_name,
            "description": schema["description"],
            "row_count": schema["row_count"],
            "columns": schema["columns"],
            "foreign_keys": schema["foreign_keys"],
            "sample_rows": sample_res["rows"],
            "distinct_values": distinct_samples
        }

catalog = SchemaCatalog()
