from functools import lru_cache
from typing import Annotated, Literal

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """All runtime configuration, loaded from environment variables / .env (repo root or api/)."""

    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

    # --- Database (connect as the read-only role; see db/init/03_readonly_role.sql)
    database_url: SecretStr = SecretStr("postgresql://analyst_ro:analyst_ro_pw@localhost:5432/analytics")
    db_schema: str = "public"
    statement_timeout_ms: int = 5000
    max_rows: int = 200

    # --- LLM
    llm_provider: Literal["anthropic", "openai"] = "anthropic"
    llm_model: str = "claude-sonnet-5-5"
    # None = provider default. Set 0 for more repeatable benchmark runs on models
    # that accept a temperature parameter.
    llm_temperature: float | None = None
    llm_max_tokens: int = 1024
    llm_timeout_s: float = 60.0

    # --- Agent
    prompt_strategy: str = "retrieval_few_shot"
    retriever: Literal["lexical", "faiss"] = "lexical"
    schema_top_k: int = 4
    few_shot_k: int = 3
    max_repair_attempts: int = 2

    # --- Security
    # Comma-separated list of accepted X-API-Key values. Empty = auth disabled (local dev only).
    api_keys: Annotated[list[SecretStr], NoDecode] = []
    rate_limit_per_minute: int = 30
    max_question_chars: int = 500
    cors_origins: Annotated[list[str], NoDecode] = []
    # Hide /docs and /openapi.json in production.
    enable_docs: bool = True
    # Serve the React UI (built into api/app/static by `npm run build` in frontend/) at /.
    enable_ui: bool = True

    # --- Logging
    log_level: str = "INFO"
    log_format: Literal["json", "text"] = "json"
    # Audit log stores generated SQL. Result rows are never logged.
    log_sql: bool = True

    @field_validator("api_keys", "cors_origins", mode="before")
    @classmethod
    def _split_csv(cls, value):
        if isinstance(value, str):
            return [v.strip() for v in value.split(",") if v.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
