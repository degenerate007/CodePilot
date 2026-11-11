"""Stable data contracts for the RAG pipeline.

These four dataclasses are the shared schema. Later phases must not rename
fields or change types without updating PROGRESS.md.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field


def stable_chunk_id(
    repo_id: str,
    file_path: str | None,
    symbol_name: str | None,
    start_line: int | None = None,
    chunk_type: str = "code",
) -> str:
    """Deterministic id from repo, path, symbol, line, and chunk type."""
    raw = f"{repo_id}|{file_path or ''}|{symbol_name or ''}|{start_line or 0}|{chunk_type}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def hash_content(text: str) -> str:
    """SHA-256 of chunk/file text, used to skip unchanged items on re-index."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class Chunk:
    chunk_id: str  # stable hash of repo, path and symbol
    chunk_type: str  # code | class_summary | commit | doc
    text: str  # what gets embedded, including context header
    file_path: str | None
    language: str | None
    symbol_name: str | None
    parent_class: str | None
    start_line: int | None
    end_line: int | None
    commit_hash: str | None
    date: str | None
    content_hash: str  # used to skip unchanged chunks on re-index
    extra: dict = field(default_factory=dict)


@dataclass
class RawFile:
    repo_id: str
    path: str
    content: str
    language: str | None
    size_bytes: int
    content_hash: str
    extra: dict = field(default_factory=dict)


@dataclass
class RawCommit:
    repo_id: str
    commit_hash: str
    author: str
    date: str
    message: str
    files: list[str]
    diff: str
    is_merge: bool = False
    parent_hashes: list[str] = field(default_factory=list)
    extra: dict = field(default_factory=dict)


@dataclass
class ScoredChunk:
    chunk: Chunk
    dense_score: float | None = None
    bm25_score: float | None = None
    fused_score: float | None = None
    rerank_score: float | None = None
