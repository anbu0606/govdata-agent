"""Learning tool: run your own SQL against the council database.

Usage (inside govdata-agent, venv active):
    python scripts/sql_playground.py "SELECT * FROM departments"
    python scripts/sql_playground.py --guard "DELETE FROM departments"

Without --guard the query runs straight on a read-only connection (SQLite itself
refuses writes). With --guard it first goes through the AST guardrail, exactly
like the agent's queries do, and shows what the guardrail decided.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.database.connection import db_manager  # noqa: E402
from src.guardrails.sql_guard import SQLGuardrail  # noqa: E402
from src.guardrails.exceptions import SQLGuardrailError  # noqa: E402


def show(result: dict) -> None:
    cols = result["columns"]
    rows = result["rows"]
    if not cols:
        print("(no columns)")
        return
    widths = [max(len(str(c)), *(len(str(r.get(c))) for r in rows)) if rows else len(str(c)) for c in cols]
    widths = [min(w, 40) for w in widths]
    print(" | ".join(str(c).ljust(w) for c, w in zip(cols, widths)))
    print("-+-".join("-" * w for w in widths))
    for r in rows:
        print(" | ".join(str(r.get(c))[:40].ljust(w) for c, w in zip(cols, widths)))
    print(f"\n{len(rows)} row(s){' (truncated)' if result['truncated'] else ''}, {result['execution_time_ms']} ms")


def main() -> int:
    p = argparse.ArgumentParser(description="Run SQL against the GovAgent database")
    p.add_argument("sql", help="The SQL query, in double quotes")
    p.add_argument("--guard", action="store_true", help="Pass the query through the AST guardrail first")
    args = p.parse_args()

    sql = args.sql
    if args.guard:
        try:
            sql = SQLGuardrail.validate_and_sanitize(sql)
            print(f"GUARDRAIL: ALLOWED. SQL that will run:\n  {sql}\n")
        except SQLGuardrailError as exc:
            print(f"GUARDRAIL: BLOCKED ({type(exc).__name__})\n  {exc}")
            return 1
    try:
        show(db_manager.execute_read_only_query(sql))
    except Exception as exc:
        print(f"DATABASE ERROR: {exc}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
