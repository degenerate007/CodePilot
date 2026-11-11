"""Phase 1 smoke tests: package imports and stable contracts."""

from __future__ import annotations

from dataclasses import fields

from backend.app.main import app
from backend.app.router import QueryType
from backend.core.config import Settings, get_settings
from backend.core.interfaces import Embedder, LLMProvider, Reranker, VectorStore
from backend.core.models import (
    Chunk,
    RawCommit,
    RawFile,
    ScoredChunk,
    hash_content,
    stable_chunk_id,
)


def test_chunk_contract_fields() -> None:
    names = {item.name for item in fields(Chunk)}
    assert names == {
        "chunk_id",
        "chunk_type",
        "text",
        "file_path",
        "language",
        "symbol_name",
        "parent_class",
        "start_line",
        "end_line",
        "commit_hash",
        "date",
        "content_hash",
        "extra",
    }


def test_raw_and_scored_contracts() -> None:
    file = RawFile(
        repo_id="demo",
        path="src/app.py",
        content="print('hi')",
        language="python",
        size_bytes=12,
        content_hash=hash_content("print('hi')"),
    )
    commit = RawCommit(
        repo_id="demo",
        commit_hash="abc123",
        author="Ada",
        date="2024-01-01",
        message="init",
        files=["src/app.py"],
        diff="",
    )
    chunk = Chunk(
        chunk_id=stable_chunk_id("demo", file.path, "main", 1),
        chunk_type="code",
        text="FILE: src/app.py\nprint('hi')",
        file_path=file.path,
        language="python",
        symbol_name="main",
        parent_class=None,
        start_line=1,
        end_line=1,
        commit_hash=commit.commit_hash,
        date=commit.date,
        content_hash=hash_content("print('hi')"),
    )
    scored = ScoredChunk(chunk=chunk, dense_score=0.9, bm25_score=0.1, fused_score=0.5)
    assert scored.rerank_score is None
    assert chunk.chunk_id == stable_chunk_id("demo", "src/app.py", "main", 1)
    assert file.content_hash == hash_content(file.content)


def test_chunk_id_is_stable() -> None:
    first = stable_chunk_id("r", "a.py", "foo", 10)
    second = stable_chunk_id("r", "a.py", "foo", 10)
    assert first == second
    assert first != stable_chunk_id("r", "a.py", "bar", 10)


def test_settings_default_llm_provider() -> None:
    settings = Settings(_env_file=None)
    assert settings.llm_provider in {"mock", "groq", "openai", "ollama"}
    assert settings.embedding_model == "BAAI/bge-base-en-v1.5"
    cached = get_settings()
    assert cached.reranker_model


def test_interfaces_are_abstract() -> None:
    for cls in (Embedder, VectorStore, LLMProvider, Reranker):
        assert getattr(cls, "__abstractmethods__", None)


def test_query_type_labels() -> None:
    assert {item.value for item in QueryType} == {"code", "history", "docs", "mixed"}


def test_fastapi_app_imports() -> None:
    routes = {route.path for route in app.routes}
    assert "/health" in routes
    assert "/docs" in routes
