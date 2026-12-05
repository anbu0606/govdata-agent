"""LLM clients: a real Gemini client (google-genai SDK) and a deterministic mock.

Both implement the same tiny interface (`generate(prompt) -> str`), so the agent
never knows which one it is talking to. That is what makes the agent testable
offline: tests inject MockLLMClient, production uses GeminiLLMClient.

GeminiLLMClient adds what a real free-tier integration needs:
- real token counts from the API response (usage_metadata), not guesses
- retries with exponential backoff on 429 (rate limit) and 5xx (server) errors
- a fallback model if the main model is rate-limited or retired (404)
- a stop sequence so the model cannot invent its own "Observation:" lines
"""

import os
import json
import time
import hashlib
import logging
from pathlib import Path
from abc import ABC, abstractmethod
from typing import Any, Callable, Dict, List, Optional

from src.config import PROJECT_ROOT, settings

logger = logging.getLogger(__name__)

# The model must stop after emitting an Action, so the real tool result can be
# inserted. Without this, LLMs often hallucinate an Observation and an answer.
REACT_STOP_SEQUENCES = ["\nObservation:"]


LLM_CACHE_DIR = PROJECT_ROOT / "data" / "llm_cache"


class DailyQuotaExceeded(RuntimeError):
    """Every model's requests-per-day quota is used up; retrying today is pointless."""


class Pacer:
    """Spaces calls out to stay under a requests-per-minute limit (avoids 429s)."""

    def __init__(self, rpm: int, sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic):
        self.interval = 60.0 / rpm if rpm and rpm > 0 else 0.0
        self._sleep, self._clock = sleep, clock
        self._last: Optional[float] = None

    def wait(self) -> None:
        if not self.interval:
            return
        if self._last is not None:
            delay = self._last + self.interval - self._clock()
            if delay > 0:
                self._sleep(delay)
        self._last = self._clock()


def _is_daily_quota(exc: Exception) -> bool:
    msg = str(exc).lower().replace(" ", "")
    return "perday" in msg or "requestsperday" in msg


class BaseLLMClient(ABC):
    """Abstract base interface for LLM inference."""

    model_name: str = "unknown"
    is_mock: bool = False

    def __init__(self) -> None:
        # Token usage of the most recent generate() call. The orchestrator reads it.
        self.last_usage: Dict[str, int] = {}

    @abstractmethod
    def generate(self, prompt: str, temperature: float = 0.0, stop: Optional[List[str]] = None) -> str:
        """Generate response text given a prompt."""


class GeminiLLMClient(BaseLLMClient):
    """Production client for the Gemini API (free tier friendly)."""

    is_mock = False

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        fallback_model: Optional[str] = None,
        max_attempts: Optional[int] = None,
        backoff_seconds: Optional[float] = None,
        sleep: Callable[[float], None] = time.sleep,
        client: Any = None,
        cache_dir: Optional[Path] = None,
        rpm: Optional[int] = None,
    ):
        super().__init__()
        self.api_key = api_key or settings.gemini_api_key or os.environ.get("GEMINI_API_KEY", "")
        if not self.api_key or self.api_key == "your_gemini_api_key_here":
            raise ValueError(
                "Gemini API key not configured. Set GEMINI_API_KEY in .env "
                "(free key: https://aistudio.google.com/)."
            )
        self.model_name = model or settings.gemini_model
        self.fallback_model = fallback_model if fallback_model is not None else settings.gemini_fallback_model
        self.max_attempts = max_attempts or settings.llm_max_attempts
        self.backoff_seconds = backoff_seconds if backoff_seconds is not None else settings.llm_backoff_seconds
        self._sleep = sleep
        self._thinking = (settings.gemini_thinking_level or "").strip()
        self._pacer = Pacer(settings.llm_rpm if rpm is None else rpm, sleep=sleep)
        self._exhausted: set = set()  # models whose daily quota ran out this run
        self.cache_dir = cache_dir if cache_dir is not None else (LLM_CACHE_DIR if settings.llm_cache else None)
        self.cache_hits = 0
        if client is not None:
            self.client = client  # injected fake, used by unit tests
        else:
            from google import genai  # imported lazily so tests never need network
            from google.genai import types
            self.client = genai.Client(
                api_key=self.api_key,
                http_options=types.HttpOptions(timeout=settings.llm_timeout_s * 1000),
            )

    @staticmethod
    def _error_code(exc: Exception) -> Optional[int]:
        code = getattr(exc, "code", None)
        return code if isinstance(code, int) else None

    def _call_once(self, model: str, prompt: str, temperature: float, stop: Optional[List[str]]) -> str:
        from google.genai import types
        thinking = types.ThinkingConfig(thinking_level=self._thinking) if self._thinking else None
        config = types.GenerateContentConfig(
            temperature=temperature,
            max_output_tokens=settings.max_output_tokens,
            stop_sequences=stop or None,
            thinking_config=thinking,
        )
        self._pacer.wait()
        response = self.client.models.generate_content(model=model, contents=prompt, config=config)
        usage = getattr(response, "usage_metadata", None)
        self.last_usage = {
            "prompt_tokens": int(getattr(usage, "prompt_token_count", 0) or 0),
            "completion_tokens": int(getattr(usage, "candidates_token_count", 0) or 0),
            "thinking_tokens": int(getattr(usage, "thoughts_token_count", 0) or 0),
            "total_tokens": int(getattr(usage, "total_token_count", 0) or 0),
        }
        self.last_usage["model"] = model  # type: ignore[assignment]
        return response.text or ""

    def _cache_path(self, prompt: str, temperature: float, stop: Optional[List[str]]) -> Optional[Path]:
        if self.cache_dir is None:
            return None
        key = json.dumps([self.model_name, self.fallback_model, prompt, temperature, stop, self._thinking])
        return self.cache_dir / f"{hashlib.sha256(key.encode()).hexdigest()[:32]}.json"

    def generate(self, prompt: str, temperature: float = 1.0, stop: Optional[List[str]] = None) -> str:
        """Call Gemini with caching, pacing, retry, backoff and model fallback."""
        cache_file = self._cache_path(prompt, temperature, stop)
        if cache_file is not None and cache_file.exists():
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            self.last_usage = cached["usage"]
            self.cache_hits += 1
            return cached["text"]
        text = self._generate_live(prompt, temperature, stop)
        if cache_file is not None:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps({"text": text, "usage": self.last_usage}), encoding="utf-8")
        return text

    def _generate_live(self, prompt: str, temperature: float, stop: Optional[List[str]]) -> str:
        models = [m for m in [self.model_name, self.fallback_model] if m and m not in self._exhausted]
        models = list(dict.fromkeys(models))  # drop duplicates, keep order
        if not models:
            raise DailyQuotaExceeded("Daily quota already used up for every configured model.")

        last_exc: Optional[Exception] = None
        for model in models:
            for attempt in range(1, self.max_attempts + 1):
                try:
                    return self._call_once(model, prompt, temperature, stop)
                except Exception as exc:  # google.genai.errors.APIError and network errors
                    last_exc = exc
                    code = self._error_code(exc)
                    if _is_daily_quota(exc):
                        # Waiting minutes won't help: remember it and move to the next model.
                        logger.warning(f"Daily quota used up for '{model}'.")
                        self._exhausted.add(model)
                        break
                    if code == 400 and self._thinking and "thinking" in str(exc).lower():
                        # Some models reject thinking_level: drop it once and retry.
                        logger.warning(f"'{model}' does not accept thinking_level; continuing without it.")
                        self._thinking = ""
                        continue
                    if code == 404:
                        logger.warning(f"Model '{model}' not found (retired or mistyped); trying fallback.")
                        break  # go straight to the next model
                    if code in (429, 500, 502, 503, 504) or code is None:
                        if attempt < self.max_attempts:
                            wait = self.backoff_seconds * (2 ** (attempt - 1))
                            logger.warning(f"Gemini {code or 'network'} error on {model}; retry {attempt} in {wait:.0f}s")
                            self._sleep(wait)
                            continue
                        break  # attempts used up on this model: try the fallback
                    # 400 (bad key / bad request), 403 etc.: retrying will not help
                    raise RuntimeError(f"Gemini API error {code}: {exc}") from exc
        if all(m in self._exhausted for m in models):
            raise DailyQuotaExceeded(
                f"Daily free-tier quota used up for {', '.join(models)}. "
                "It resets at midnight Pacific time; rerun then (cached replies are reused)."
            ) from last_exc
        raise RuntimeError(f"Gemini API failed after retries and fallback: {last_exc}") from last_exc


class MockLLMClient(BaseLLMClient):
    """Deterministic mock LLM for offline unit tests, CI and demos without a key.

    Its answers are scripted, so anything produced by it is NOT evidence of
    model quality. The agent eval refuses to run on it unless --allow-mock is set.
    """

    model_name = "mock"
    is_mock = True

    def __init__(self, scripted_responses: Optional[List[str]] = None):
        super().__init__()
        self.scripted_responses: List[str] = list(scripted_responses or [])
        self.call_count: int = 0
        self.history: List[str] = []

    def add_response(self, response: str) -> None:
        """Enqueue a scripted response."""
        self.scripted_responses.append(response)

    def generate(self, prompt: str, temperature: float = 0.0, stop: Optional[List[str]] = None) -> str:
        """Return the next scripted response, or a simple heuristic simulation."""
        self.call_count += 1
        self.history.append(prompt)
        self.last_usage = {"prompt_tokens": 0, "completion_tokens": 0, "thinking_tokens": 0, "total_tokens": 0}

        if self.scripted_responses:
            return self.scripted_responses.pop(0)

        # Only look at the most recent step of the trajectory, not the system rules.
        history = prompt.split("### Trajectory History:")[-1]
        history = history.split("Self-correction retries left:")[0]
        history = "Step " + history.rsplit("Step ", 1)[-1] if "Step " in history else history

        if "Error Feedback:" in history:
            if "pothole_department" in history or "no such column" in history.lower() or "could not be resolved" in history:
                return (
                    "Thought: The previous query used a column that does not exist. The department name "
                    "column is 'name' in table 'departments'. I will correct the SQL.\n"
                    "Action: {\"tool\": \"execute_query\", \"arguments\": {\"sql_query\": "
                    "\"SELECT d.name, COUNT(i.incident_id) AS total_incidents FROM departments d "
                    "LEFT JOIN service_incidents i ON d.dept_id = i.dept_id GROUP BY d.name ORDER BY total_incidents DESC;\"}}"
                )
            return (
                "Thought: My previous query was blocked by the guardrail. I will use a safe read-only SELECT.\n"
                "Action: {\"tool\": \"execute_query\", \"arguments\": {\"sql_query\": "
                "\"SELECT dept_id, name, division FROM departments ORDER BY dept_id;\"}}"
            )

        if "Observation:" in history:
            return (
                "Thought: I have the query results and can answer.\n"
                "Final Answer: [MOCK ANSWER] The mock LLM ran a fixed incident-count query. "
                "Set GEMINI_API_KEY in .env for real answers."
            )

        return (
            "Thought: I need incident counts per department.\n"
            "Action: {\"tool\": \"execute_query\", \"arguments\": {\"sql_query\": "
            "\"SELECT d.name, COUNT(i.incident_id) AS total_incidents FROM departments d "
            "LEFT JOIN service_incidents i ON d.dept_id = i.dept_id GROUP BY d.name ORDER BY total_incidents DESC;\"}}"
        )


def get_llm_client(force_mock: bool = False, scripted_responses: Optional[List[str]] = None) -> BaseLLMClient:
    """Return GeminiLLMClient when a real key is configured, otherwise MockLLMClient."""
    api_key = settings.gemini_api_key or os.environ.get("GEMINI_API_KEY", "")
    if not force_mock and api_key and api_key != "your_gemini_api_key_here":
        try:
            return GeminiLLMClient(api_key=api_key)
        except Exception as exc:
            logger.warning(f"Could not create GeminiLLMClient ({exc}); falling back to MockLLMClient.")
    return MockLLMClient(scripted_responses=scripted_responses)
