"""Semantic and code search endpoints."""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from backend.app.dependencies import get_current_user
from backend.app.generation.rag_pipeline import RAGPipeline
from backend.app.schemas import SearchRequest
from backend.core.database import get_db

router = APIRouter(tags=["Search"])


@router.post("/embeddings/search/")
@router.post("/embeddings/search")
@router.post("/search/")
@router.post("/search")
def search_code(
    payload: SearchRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    query = payload.query.strip()
    if not query:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Query cannot be empty.")

    target_repos = payload.repository_ids
    if payload.repository_id:
        target_repos = [payload.repository_id]

    start_time = time.time()
    pipeline = RAGPipeline()

    all_scored = []
    if target_repos:
        for r_id in target_repos:
            scored = pipeline.retrieve(query=query, repository_id=r_id, top_k=payload.limit)
            all_scored.extend(scored)
    else:
        # User repos
        with get_db() as conn:
            user_repos = conn.execute(
                "SELECT id FROM repositories WHERE owner_id = ?",
                (current_user["id"],),
            ).fetchall()

        for r_row in user_repos:
            scored = pipeline.retrieve(query=query, repository_id=r_row["id"], top_k=payload.limit)
            all_scored.extend(scored)

    # Sort by relevance
    all_scored.sort(key=lambda x: x.rerank_score if x.rerank_score is not None else (x.fused_score or x.dense_score or 0.0), reverse=True)
    all_scored = all_scored[: payload.limit]

    results = []
    for sc in all_scored:
        chunk = sc.chunk
        score = sc.rerank_score if sc.rerank_score is not None else (sc.fused_score or sc.dense_score or 0.0)
        results.append(
            {
                "chunk_id": chunk.chunk_id,
                "content": chunk.text,
                "file_path": chunk.file_path or "",
                "symbol_name": chunk.symbol_name,
                "chunk_type": chunk.chunk_type,
                "start_line": chunk.start_line or 0,
                "end_line": chunk.end_line or 0,
                "language": chunk.language or "",
                "relevance_score": round(score, 4),
                "repository_id": chunk.extra.get("repo_id", ""),
            }
        )

    elapsed_ms = round((time.time() - start_time) * 1000)

    # Log query in analytics
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO query_logs (
                id, user_id, query_type, query_text, repository_id, results_count, latency_ms, created_at
            ) VALUES (hex(randomblob(16)), ?, 'search', ?, ?, ?, ?, datetime('now'))
            """,
            (
                current_user["id"],
                query,
                target_repos[0] if target_repos else None,
                len(results),
                elapsed_ms,
            ),
        )
        conn.commit()

    return {
        "status": "success",
        "data": {
            "results": results,
            "total": len(results),
            "query_time_ms": elapsed_ms,
        },
        "results": results,
    }
