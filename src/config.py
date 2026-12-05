"""Central configuration for GovData-Agent.

Every setting can be overridden with an environment variable or a line in `.env`
(the alias shown in each Field). Pydantic Settings reads `.env` automatically.
"""

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field

# Project root path (govdata-agent directory)
PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Central configuration for GovData-Agent."""

    # Environment
    app_env: str = Field(default="development", alias="APP_ENV")

    # LLM settings (Gemini free tier). Model IDs change: check
    # https://ai.google.dev/gemini-api/docs/deprecations before relying on one.
    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")
    gemini_model: str = Field(default="gemini-3.6-flash", alias="GEMINI_MODEL")
    gemini_fallback_model: str = Field(default="gemini-3.5-flash-lite", alias="GEMINI_FALLBACK_MODEL")
    # Google recommends keeping Gemini 3 models at temperature 1.0: lower values can cause
    # looping or worse reasoning. Determinism comes from the guardrail and evals, not temperature.
    temperature: float = Field(default=1.0, alias="TEMPERATURE")
    # minimal | low | medium | high, or empty for the model default (high on Gemini 3 Flash).
    # "low" keeps latency and free-tier token use down; raise it if accuracy suffers.
    gemini_thinking_level: str = Field(default="low", alias="GEMINI_THINKING_LEVEL")
    max_output_tokens: int = Field(default=8192, alias="MAX_OUTPUT_TOKENS")
    llm_max_attempts: int = Field(default=4, alias="LLM_MAX_ATTEMPTS")
    llm_backoff_seconds: float = Field(default=4.0, alias="LLM_BACKOFF_SECONDS")
    # Free-tier helpers (lessons from the DocIntel benchmark run):
    # LLM_RPM paces calls under the per-minute limit instead of hitting 429s (0 = off).
    llm_rpm: int = Field(default=0, alias="LLM_RPM")
    llm_timeout_s: int = Field(default=60, alias="LLM_TIMEOUT_S")
    # LLM_CACHE saves every reply in data/llm_cache/ so an interrupted eval resumes
    # without re-spending the daily quota. The eval turns it on; the app leaves it off.
    llm_cache: bool = Field(default=False, alias="LLM_CACHE")
    # Optional paid-tier prices (USD per 1M tokens) for "what would this cost" estimates.
    # Free tier = 0. Fill these in from the pricing page if you want paid-equivalent costs.
    price_input_per_m: float = Field(default=0.0, alias="PRICE_INPUT_PER_M")
    price_output_per_m: float = Field(default=0.0, alias="PRICE_OUTPUT_PER_M")

    # Database settings
    database_url: str = Field(
        default=f"sqlite:///{PROJECT_ROOT / 'data' / 'govdata.db'}",
        alias="DATABASE_URL"
    )

    # Agent limits and AST guardrails
    max_steps: int = Field(default=6, alias="MAX_STEPS")
    max_retries: int = Field(default=2, alias="MAX_RETRIES")
    default_sql_limit: int = Field(default=100, alias="DEFAULT_SQL_LIMIT")
    max_sql_limit: int = Field(default=500, alias="MAX_SQL_LIMIT")
    statement_timeout_ms: int = Field(default=5000, alias="STATEMENT_TIMEOUT_MS")
    # Comma-separated "table.column" pairs the agent may never read (PII denylist), e.g.
    # BLOCKED_COLUMNS=departments.head_of_department
    blocked_columns: str = Field(default="", alias="BLOCKED_COLUMNS")

    # MCP configuration. MCP_TRANSPORT=inprocess (fast, default) or stdio (real
    # JSON-RPC over a subprocess, exactly how Claude Desktop or an IDE would connect).
    mcp_server_name: str = Field(default="GovData-Agent-Tools", alias="MCP_SERVER_NAME")
    mcp_server_port: int = Field(default=8001, alias="MCP_SERVER_PORT")
    mcp_transport: str = Field(default="inprocess", alias="MCP_TRANSPORT")

    # Telemetry
    traces_dir: str = Field(default=str(PROJECT_ROOT / "data" / "traces"), alias="TRACES_DIR")

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore"
    )

    @property
    def sqlite_db_path(self) -> Path:
        """Resolve the SQLite database file path if using SQLite."""
        if self.database_url.startswith("sqlite:///"):
            path_part = self.database_url.replace("sqlite:///", "")
            path_obj = Path(path_part)
            if not path_obj.is_absolute():
                return PROJECT_ROOT / path_obj
            return path_obj
        return PROJECT_ROOT / "data" / "govdata.db"

    @property
    def blocked_column_set(self) -> set:
        """BLOCKED_COLUMNS parsed into {("table", "column"), ...}."""
        pairs = set()
        for item in self.blocked_columns.split(","):
            item = item.strip().lower()
            if "." in item:
                tbl, col = item.split(".", 1)
                pairs.add((tbl.strip(), col.strip()))
        return pairs

    @property
    def has_real_gemini_key(self) -> bool:
        key = (self.gemini_api_key or "").strip()
        return bool(key) and key != "your_gemini_api_key_here"


settings = Settings()
