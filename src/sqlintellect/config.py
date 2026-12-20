"""Application settings, loaded from environment variables / a git-ignored .env file.

Why pydantic-settings: every setting is typed and validated at startup, so a
missing password fails loudly at boot instead of mysteriously mid-request.
"""

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- database ---
    postgres_db: str = "itsm"
    postgres_host: str = "localhost"
    postgres_port: int = 5433
    db_admin_user: str = "sqlintellect_admin"
    db_admin_password: SecretStr
    db_ro_user: str = "sqlintellect_ro"
    db_ro_password: SecretStr

    # --- LLM ---
    llm_provider: Literal["ollama", "anthropic", "openai", "gemini"] = "ollama"
    llm_model: str = "qwen2.5:7b"
    embed_model: str = "nomic-embed-text"
    # Ollama silently truncates prompts beyond its context window (often 2-4k tokens),
    # which would drop the schema without any error. Set it explicitly.
    llm_num_ctx: int = 8192
    # Model for the independent second attempt in the agreement check. Empty = same model.
    # A different model decorrelates errors (stronger evidence) but costs a model swap.
    verify_llm_model: str = ""
    ollama_base_url: str = "http://localhost:11434"
    anthropic_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None

    log_level: str = "INFO"

    # --- API (Phase 4) ---
    # History and feedback live in a SEPARATE local SQLite file, never in the ITSM database:
    # the app's DB role is read-only by design, and answer rows (possible PII) are not stored.
    history_db_path: str = "data/history.db"
    api_key: SecretStr | None = None          # empty/unset = no auth (fine on localhost only)
    api_rate_limit_per_minute: int = 20       # per client; each question costs ~4 LLM calls
    api_max_concurrent_queries: int = 2       # the local GPU serialises anyway; this bounds the queue
    api_base_url: str = "http://localhost:8000"   # where the Streamlit UI finds the API

    def _url(self, user: str, password: SecretStr) -> URL:
        # URL.create escapes special characters in passwords for us; string
        # concatenation of a connection URL is a classic source of bugs.
        return URL.create(
            "postgresql+psycopg",
            username=user,
            password=password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )

    @property
    def admin_url(self) -> URL:
        return self._url(self.db_admin_user, self.db_admin_password)

    @property
    def ro_url(self) -> URL:
        return self._url(self.db_ro_user, self.db_ro_password)


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # values come from the environment
