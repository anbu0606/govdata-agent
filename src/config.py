from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field

# Project root path (govdata-agent directory)
PROJECT_ROOT = Path(__file__).resolve().parent.parent

class Settings(BaseSettings):
    """Central configuration for GovData-Agent."""
    
    # Environment
    app_env: str = Field(default="development", alias="APP_ENV")
    
    # LLM Settings
    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")
    gemini_model: str = Field(default="gemini-2.0-flash", alias="GEMINI_MODEL")
    temperature: float = Field(default=0.0, alias="TEMPERATURE")
    
    # Database Settings
    database_url: str = Field(
        default=f"sqlite:///{PROJECT_ROOT / 'data' / 'govdata.db'}",
        alias="DATABASE_URL"
    )
    
    # Operational Limits & AST Guardrails
    max_steps: int = Field(default=5, alias="MAX_STEPS")
    max_retries: int = Field(default=2, alias="MAX_RETRIES")
    default_sql_limit: int = Field(default=100, alias="DEFAULT_SQL_LIMIT")
    max_sql_limit: int = Field(default=500, alias="MAX_SQL_LIMIT")
    statement_timeout_ms: int = Field(default=5000, alias="STATEMENT_TIMEOUT_MS")
    
    # MCP Configuration
    mcp_server_name: str = Field(default="GovData-Agent-Tools", alias="MCP_SERVER_NAME")
    mcp_server_port: int = Field(default=8001, alias="MCP_SERVER_PORT")
    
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

settings = Settings()
