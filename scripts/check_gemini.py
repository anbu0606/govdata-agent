"""Check that your Gemini key and model work: one tiny request, real token counts.

Usage (inside govdata-agent):  python scripts/check_gemini.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import settings  # noqa: E402
from src.agent.llm_client import GeminiLLMClient  # noqa: E402


def main() -> int:
    if not settings.has_real_gemini_key:
        print("No GEMINI_API_KEY found. Copy .env.example to .env and paste your key from https://aistudio.google.com/")
        return 1
    client = GeminiLLMClient()
    print(f"Model: {client.model_name} (fallback: {client.fallback_model or 'none'})")
    try:
        text = client.generate("Reply with exactly: GovAgent is connected.")
    except Exception as exc:
        print(f"FAILED: {exc}")
        return 2
    print(f"Reply: {text.strip()}")
    print(f"Usage: {client.last_usage}")
    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
