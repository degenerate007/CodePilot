"""Application settings loaded from environment / .env files."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "backend/.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    llm_provider: str = "mock"
    groq_api_key: str = ""
    groq_model: str = "qwen/qwen3.8-27b"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    openai_embedding_model: str = "text-embedding-3-small"
    voyage_api_key: str = ""
    voyage_embedding_model: str = "voyage-code-3"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "codellama:7b"

    embedding_provider: str = "local"
    embedding_model: str = "BAAI/bge-base-en-v1.5"
    reranker_model: str = "BAAI/bge-reranker-base"

    vector_store: str = "chroma"
    chroma_path: str = "data/chroma"
    qdrant_url: str = "http://localhost:6333"

    metadata_db_path: str = "data/metadata.db"
    repos_path: str = "data/repos"

    clone_depth: int = 1
    max_file_size: int = 1_048_576
    max_files_per_repo: int = 50_000
    max_commit_diff_chars: int = 20_000

    retrieve_dense_k: int = 30
    retrieve_bm25_k: int = 30
    rrf_k: int = 60
    rerank_top_k: int = 8
    context_token_budget: int = 3500

    api_host: str = "0.0.0.0"
    api_port: int = 8000
    cors_allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000,http://127.0.0.1:3000,http://localhost:8501,http://127.0.0.1:8501"
    log_level: str = "INFO"

    jwt_secret_key: str = "super-secret-jwt-key-codepilot-2026"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 60
    jwt_refresh_token_expire_days: int = 7
    sqlite_db_path: str = "data/codepilot.db"

    github_client_id: str = ""
    github_client_secret: str = ""
    github_webhook_secret: str = ""
    encryption_key: str = "ZmDfcTF7_60GrrY167zsiPd67pEvs0aGOv2oasOM1Pg="

    @property
    def cors_origins(self) -> list[str]:
        return [item.strip() for item in self.cors_allowed_origins.split(",") if item.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
