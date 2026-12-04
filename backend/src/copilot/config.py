"""Typed environment settings. Every env var is read here."""

import os
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/src/copilot/config.py -> repository root
REPO_ROOT = Path(__file__).resolve().parents[3]
_ENV_FILE = REPO_ROOT / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILE if _ENV_FILE.is_file() else None,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    google_api_key_1: SecretStr
    google_api_key_2: SecretStr
    google_api_key_3: SecretStr

    llm_model: str = "gemini-3.5-flash-lite"
    llm_fallback_model_1: str = "gemini-3.1-flash-lite"
    llm_fallback_model_2: str = "gemini-3.6-flash"
    llm_thinking_level: str = "MINIMAL"
    llm_temperature: float = 0.1
    llm_timeout_s: float = 60
    llm_max_output_tokens: int = 2048

    embedding_model: str = "gemini-embedding-001"
    embedding_dim: int = 768

    database_url: str = "postgresql://copilot:copilot@db:5432/copilot"
    postgres_port: int = 5432

    demo_user_id: str = "demo"
    visitor_cookie_secret: SecretStr = SecretStr("")
    max_upload_mb: int = 20
    job_poll_interval_s: float = 1.5
    job_max_attempts: int = 3
    job_stale_lock_minutes: int = 5
    chunk_target_tokens: int = 350
    chunk_overlap_tokens: int = 50
    embed_batch_size: int = 32
    retrieval_top_k_vector: int = 20
    retrieval_top_k_fts: int = 20
    retrieval_final_k: int = 6
    retrieval_rrf_k: int = 60
    retrieval_min_similarity: float = 0.55
    agent_max_tool_rounds: int = 5
    agent_history_turns: int = 4
    price_input_per_m: float = 0.0
    price_output_per_m: float = 0.0
    price_embed_per_m: float = 0.0
    phoenix_collector_endpoint: str = ""
    phoenix_project_name: str = "creative-copilot"
    phoenix_ui_url: str = "http://localhost:6006"
    eval_api_url: str = "http://localhost:8000"
    cors_origins: str = (
        "http://localhost:5173,http://localhost:8080,https://creative-copilot-project.vercel.app"
    )

    @field_validator("google_api_key_1", "google_api_key_2", "google_api_key_3")
    @classmethod
    def key_is_present(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("Gemini API key is empty")
        return value

    @field_validator("llm_model", "llm_fallback_model_1", "llm_fallback_model_2", "embedding_model")
    @classmethod
    def model_id_is_present(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("model id is empty")
        return text

    @field_validator("database_url", mode="before")
    @classmethod
    def database_url_prefers_hosted(cls, value: object) -> object:
        text = str(value or "").strip()
        if text and not _is_compose_database(text):
            return text
        hosted = hosted_database_url()
        return hosted or text

    @field_validator("database_url")
    @classmethod
    def database_url_is_postgres(cls, value: str) -> str:
        text = value.strip()
        if not text.startswith(("postgresql://", "postgres://")):
            raise ValueError("DATABASE_URL must be a PostgreSQL URL")
        return text

    @field_validator("demo_user_id")
    @classmethod
    def demo_user_is_present(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("demo user id is empty")
        return text

    @field_validator("visitor_cookie_secret")
    @classmethod
    def visitor_secret_is_present(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("visitor cookie secret is empty")
        return value

    @field_validator(
        "max_upload_mb",
        "job_max_attempts",
        "job_stale_lock_minutes",
        "chunk_target_tokens",
        "embed_batch_size",
        "retrieval_top_k_vector",
        "retrieval_top_k_fts",
        "retrieval_final_k",
        "retrieval_rrf_k",
        "agent_max_tool_rounds",
        "agent_history_turns",
        "llm_max_output_tokens",
        "postgres_port",
    )
    @classmethod
    def count_is_positive(cls, value: int) -> int:
        if value < 1:
            raise ValueError("must be at least 1")
        return value

    @field_validator("job_poll_interval_s")
    @classmethod
    def interval_is_positive(cls, value: float) -> float:
        if value <= 0:
            raise ValueError("poll interval must be greater than 0")
        return value

    @field_validator("llm_timeout_s")
    @classmethod
    def timeout_is_long_enough(cls, value: float) -> float:
        if value < 10:
            raise ValueError("Gemini timeout must be at least 10 seconds")
        return value

    @field_validator("chunk_overlap_tokens")
    @classmethod
    def overlap_is_non_negative(cls, value: int) -> int:
        if value < 0:
            raise ValueError("overlap must be zero or more")
        return value

    @field_validator("retrieval_min_similarity")
    @classmethod
    def similarity_is_fraction(cls, value: float) -> float:
        if not 0 <= value <= 1:
            raise ValueError("similarity must be from 0 to 1")
        return value

    @field_validator("price_input_per_m", "price_output_per_m", "price_embed_per_m")
    @classmethod
    def price_is_not_negative(cls, value: float) -> float:
        if value < 0:
            raise ValueError("price must be zero or more")
        return value

    def api_keys(self) -> list[str]:
        return [
            self.google_api_key_1.get_secret_value().strip(),
            self.google_api_key_2.get_secret_value().strip(),
            self.google_api_key_3.get_secret_value().strip(),
        ]

    def chat_models(self) -> list[str]:
        return [self.llm_model, self.llm_fallback_model_1, self.llm_fallback_model_2]


def hosted_database_url() -> str | None:
    """A Postgres URL from Railway-style variables, when DATABASE_URL still points at Compose."""
    for name in ("DATABASE_PRIVATE_URL", "DATABASE_PUBLIC_URL"):
        value = os.environ.get(name, "").strip()
        if value.startswith(("postgresql://", "postgres://")) and not _is_compose_database(value):
            return value
    host = os.environ.get("PGHOST", "").strip()
    user = os.environ.get("PGUSER", "").strip()
    database = os.environ.get("PGDATABASE", "").strip()
    if not host or host == "db" or not user or not database:
        return None
    port = os.environ.get("PGPORT", "5432").strip() or "5432"
    password = quote(os.environ.get("PGPASSWORD", ""), safe="")
    return f"postgresql://{quote(user, safe='')}:{password}@{host}:{port}/{database}"


def _is_compose_database(url: str) -> bool:
    return "@db:" in url or "@db/" in url


def cors_origin_list(raw: str) -> list[str]:
    """Browser origins allowed to call the API, from a comma-separated setting."""
    return [item.strip().rstrip("/") for item in raw.split(",") if item.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
