"""Persistent SQLite-backed vector store implementing VectorStore ABC."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from backend.core.database import get_db
from backend.core.interfaces import VectorStore
from backend.core.models import Chunk, ScoredChunk


class SQLiteVectorStore(VectorStore):
    """Vector store using SQLite for metadata and embeddings with cosine similarity."""

    def upsert(self, chunks: Sequence[Chunk], embeddings: Sequence[Sequence[float]]) -> None:
        if not chunks:
            return

        with get_db() as conn:
            cursor = conn.cursor()
            for chunk, emb in zip(chunks, embeddings, strict=False):
                cursor.execute(
                    """
                    INSERT INTO code_chunks (
                        id, repository_id, file_path, language, symbol_name,
                        parent_class, start_line, end_line, chunk_type, text,
                        content_hash, embedding_json, extra_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
                    ON CONFLICT(id) DO UPDATE SET
                        text=excluded.text,
                        content_hash=excluded.content_hash,
                        embedding_json=excluded.embedding_json,
                        extra_json=excluded.extra_json
                    """,
                    (
                        chunk.chunk_id,
                        chunk.extra.get("repo_id", "") or chunk.chunk_id.split("|")[0],
                        chunk.file_path or "",
                        chunk.language or "",
                        chunk.symbol_name,
                        chunk.parent_class,
                        chunk.start_line or 0,
                        chunk.end_line or 0,
                        chunk.chunk_type,
                        chunk.text,
                        chunk.content_hash,
                        json.dumps(list(emb)),
                        json.dumps(chunk.extra),
                    ),
                )
            conn.commit()

    def delete(self, chunk_ids: Sequence[str]) -> None:
        if not chunk_ids:
            return
        placeholders = ",".join("?" for _ in chunk_ids)
        with get_db() as conn:
            conn.execute(f"DELETE FROM code_chunks WHERE id IN ({placeholders})", list(chunk_ids))
            conn.commit()

    def query(
        self,
        embedding: Sequence[float],
        k: int = 10,
        filters: dict[str, Any] | None = None,
    ) -> list[ScoredChunk]:
        query_vec = list(embedding)
        q_norm = sum(x * x for x in query_vec) ** 0.5 or 1.0

        sql = "SELECT id, repository_id, file_path, language, symbol_name, parent_class, start_line, end_line, chunk_type, text, content_hash, embedding_json, extra_json FROM code_chunks WHERE embedding_json IS NOT NULL"
        params: list[Any] = []

        if filters:
            if "repository_id" in filters:
                sql += " AND repository_id = ?"
                params.append(filters["repository_id"])
            if "language" in filters:
                sql += " AND language = ?"
                params.append(filters["language"])
            if "chunk_type" in filters:
                sql += " AND chunk_type = ?"
                params.append(filters["chunk_type"])

        with get_db() as conn:
            rows = conn.execute(sql, params).fetchall()

        scored: list[ScoredChunk] = []

        for row in rows:
            emb_str = row["embedding_json"]
            if not emb_str:
                continue

            emb = json.loads(emb_str)
            dot = sum(a * b for a, b in zip(query_vec, emb, strict=False))
            emb_norm = sum(x * x for x in emb) ** 0.5 or 1.0
            cos_sim = dot / (q_norm * emb_norm)

            extra = json.loads(row["extra_json"]) if row["extra_json"] else {}
            chunk = Chunk(
                chunk_id=row["id"],
                chunk_type=row["chunk_type"],
                text=row["text"],
                file_path=row["file_path"],
                language=row["language"],
                symbol_name=row["symbol_name"],
                parent_class=row["parent_class"],
                start_line=row["start_line"],
                end_line=row["end_line"],
                commit_hash=extra.get("commit_hash"),
                date=extra.get("date"),
                content_hash=row["content_hash"],
                extra=extra,
            )
            scored.append(ScoredChunk(chunk=chunk, dense_score=round(cos_sim, 4)))

        scored.sort(key=lambda x: x.dense_score or 0.0, reverse=True)
        return scored[:k]

    def get(self, chunk_id: str) -> Chunk | None:
        with get_db() as conn:
            row = conn.execute("SELECT * FROM code_chunks WHERE id = ?", (chunk_id,)).fetchone()
            if not row:
                return None
            extra = json.loads(row["extra_json"]) if row["extra_json"] else {}
            return Chunk(
                chunk_id=row["id"],
                chunk_type=row["chunk_type"],
                text=row["text"],
                file_path=row["file_path"],
                language=row["language"],
                symbol_name=row["symbol_name"],
                parent_class=row["parent_class"],
                start_line=row["start_line"],
                end_line=row["end_line"],
                commit_hash=extra.get("commit_hash"),
                date=extra.get("date"),
                content_hash=row["content_hash"],
                extra=extra,
            )

    def existing_content_hashes(self, repo_id: str | None = None) -> dict[str, str]:
        with get_db() as conn:
            if repo_id:
                rows = conn.execute(
                    "SELECT id, content_hash FROM code_chunks WHERE repository_id = ?",
                    (repo_id,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT id, content_hash FROM code_chunks").fetchall()
            return {row["id"]: row["content_hash"] for row in rows}
