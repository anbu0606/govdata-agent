"""Learning tool: print the exact first prompt the agent sends to Gemini.

Usage (inside govdata-agent, venv active):
    python scripts/show_prompt.py "Which department overspent most in Q3 2025?"
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.agent.prompts import build_react_prompt  # noqa: E402
from src.database.schema_catalog import catalog  # noqa: E402

question = sys.argv[1] if len(sys.argv) > 1 else "How many departments are there?"
prompt = build_react_prompt(question, catalog.format_schema_markdown(), steps=[])
print(prompt)
print(f"\n--- {len(prompt):,} characters, roughly {len(prompt) // 4:,} tokens ---")
