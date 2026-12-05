"""GeminiLLMClient behaviour, tested with a fake SDK client (no network, no key needed)."""

from types import SimpleNamespace
import pytest

from src.agent.llm_client import GeminiLLMClient, MockLLMClient, get_llm_client, REACT_STOP_SEQUENCES


class FakeAPIError(Exception):
    def __init__(self, code):
        super().__init__(f"HTTP {code}")
        self.code = code


class FakeModels:
    """Plays back a script: each item is an exception to raise or a text to return."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def generate_content(self, model, contents, config):
        self.calls.append({"model": model, "config": config})
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        usage = SimpleNamespace(prompt_token_count=120, candidates_token_count=30,
                                thoughts_token_count=12, total_token_count=162)
        return SimpleNamespace(text=item, usage_metadata=usage)


def make_client(script, **kw):
    fake = SimpleNamespace(models=FakeModels(script))
    sleeps = []
    client = GeminiLLMClient(api_key="test-key", model="main-model", fallback_model="backup-model",
                             max_attempts=3, backoff_seconds=1.0, sleep=sleeps.append, client=fake, **kw)
    return client, fake.models, sleeps


def test_returns_text_and_real_token_usage():
    client, models, _ = make_client(["Final Answer: 6"])
    assert client.generate("q") == "Final Answer: 6"
    assert client.last_usage["prompt_tokens"] == 120
    assert client.last_usage["completion_tokens"] == 30
    assert client.last_usage["thinking_tokens"] == 12


def test_stop_sequence_passed_to_api():
    client, models, _ = make_client(["ok"])
    client.generate("q", stop=REACT_STOP_SEQUENCES)
    assert models.calls[0]["config"].stop_sequences == REACT_STOP_SEQUENCES


def test_retries_429_with_exponential_backoff():
    client, models, sleeps = make_client([FakeAPIError(429), FakeAPIError(429), "done"])
    assert client.generate("q") == "done"
    assert sleeps == [1.0, 2.0]
    assert [c["model"] for c in models.calls] == ["main-model"] * 3


def test_falls_back_after_rate_limit_attempts_used_up():
    client, models, sleeps = make_client([FakeAPIError(429)] * 3 + ["from backup"])
    assert client.generate("q") == "from backup"
    assert models.calls[-1]["model"] == "backup-model"


def test_falls_back_immediately_on_retired_model_404():
    client, models, sleeps = make_client([FakeAPIError(404), "from backup"])
    assert client.generate("q") == "from backup"
    assert sleeps == []


def test_bad_request_is_not_retried():
    client, models, sleeps = make_client([FakeAPIError(400)])
    with pytest.raises(RuntimeError, match="400"):
        client.generate("q")
    assert len(models.calls) == 1


def test_missing_key_rejected():
    with pytest.raises(ValueError):
        GeminiLLMClient(api_key="your_gemini_api_key_here", client=object())


def test_factory_uses_mock_without_key(monkeypatch):
    from src.config import settings
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    client = get_llm_client()
    assert isinstance(client, MockLLMClient) and client.is_mock


def test_thinking_level_and_temperature_sent():
    client, models, _ = make_client(["ok"])
    client.generate("q")
    cfg = models.calls[0]["config"]
    assert cfg.temperature == 1.0                      # Google's recommendation for Gemini 3
    assert cfg.thinking_config.thinking_level is not None


# ---- Free-tier hardening (ported from the DocIntel benchmark run, Dec 2026) ----
from src.agent.llm_client import DailyQuotaExceeded, Pacer


class FakeQuotaError(FakeAPIError):
    def __init__(self):
        super().__init__(429)
        self.args = ("429 RESOURCE_EXHAUSTED: GenerateRequestsPerDayPerProjectPerModel-FreeTier",)

    def __str__(self):
        return self.args[0]


def test_daily_quota_skips_retries_and_uses_fallback():
    client, models, sleeps = make_client([FakeQuotaError(), "from backup"])
    assert client.generate("q") == "from backup"
    assert sleeps == []                       # no pointless backoff on a daily limit


def test_daily_quota_on_every_model_raises_clear_error():
    client, models, _ = make_client([FakeQuotaError(), FakeQuotaError()])
    with pytest.raises(DailyQuotaExceeded):
        client.generate("q")
    with pytest.raises(DailyQuotaExceeded):  # remembered: no more calls today
        client.generate("q2")
    assert len(models.calls) == 2


def test_thinking_level_dropped_when_model_rejects_it():
    err = FakeAPIError(400)
    err.args = ("400 thinking_level is not supported for this model",)
    client, models, _ = make_client([err, "ok"])
    assert client.generate("q") == "ok"
    assert models.calls[-1]["config"].thinking_config is None


def test_reply_cache_avoids_second_api_call(tmp_path):
    fake = SimpleNamespace(models=FakeModels(["cached answer"]))
    client = GeminiLLMClient(api_key="k", model="m", fallback_model="", client=fake,
                             sleep=lambda s: None, cache_dir=tmp_path)
    assert client.generate("same prompt") == "cached answer"
    assert client.generate("same prompt") == "cached answer"   # served from disk
    assert len(fake.models.calls) == 1 and client.cache_hits == 1
    assert client.last_usage["prompt_tokens"] == 120


def test_pacer_spaces_calls():
    t = [0.0]
    slept = []
    p = Pacer(rpm=12, sleep=lambda s: (slept.append(s), t.__setitem__(0, t[0] + s)), clock=lambda: t[0])
    p.wait(); p.wait()
    assert slept == [5.0]                      # 60 s / 12 rpm
