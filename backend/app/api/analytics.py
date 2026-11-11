"""Analytics and usage tracking endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from backend.app.dependencies import get_current_user
from backend.core.database import get_db

router = APIRouter(prefix="/analytics", tags=["Analytics"])


@router.get("/dashboard/")
@router.get("/dashboard")
def get_dashboard_stats(current_user: dict[str, Any] = Depends(get_current_user)):
    with get_db() as conn:
        total_repos = conn.execute(
            "SELECT COUNT(*) FROM repositories WHERE owner_id = ?",
            (current_user["id"],),
        ).fetchone()[0]

        total_conversations = conn.execute(
            "SELECT COUNT(*) FROM conversations WHERE user_id = ?",
            (current_user["id"],),
        ).fetchone()[0]

        total_queries = conn.execute(
            "SELECT COUNT(*) FROM query_logs WHERE user_id = ?",
            (current_user["id"],),
        ).fetchone()[0]

        token_row = conn.execute(
            "SELECT SUM(tokens_used) FROM query_logs WHERE user_id = ?",
            (current_user["id"],),
        ).fetchone()
        total_tokens = token_row[0] if token_row and token_row[0] else 0

        recent_logs = conn.execute(
            "SELECT * FROM query_logs WHERE user_id = ? ORDER BY created_at DESC LIMIT 10",
            (current_user["id"],),
        ).fetchall()

        recent_queries = [
            {
                "id": r["id"],
                "query_type": r["query_type"],
                "query_text": r["query_text"],
                "repository_id": r["repository_id"],
                "results_count": r["results_count"],
                "latency_ms": r["latency_ms"],
                "created_at": r["created_at"],
            }
            for r in recent_logs
        ]

    data = {
        "total_repositories": total_repos,
        "total_conversations": total_conversations,
        "total_queries": total_queries,
        "total_ai_interactions": total_queries,
        "total_tokens_used": total_tokens,
        "recent_queries": recent_queries,
    }
    return {"status": "success", "data": data}


@router.get("/repositories/{repo_id}/")
@router.get("/repositories/{repo_id}")
def get_repository_analytics(
    repo_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    with get_db() as conn:
        repo = conn.execute(
            "SELECT * FROM repositories WHERE id = ? AND owner_id = ?",
            (repo_id, current_user["id"]),
        ).fetchone()
        if not repo:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")

        conv_count = conn.execute(
            "SELECT COUNT(*) FROM conversations WHERE repository_id = ?",
            (repo_id,),
        ).fetchone()[0]

        chunk_count = conn.execute(
            "SELECT COUNT(*) FROM code_chunks WHERE repository_id = ?",
            (repo_id,),
        ).fetchone()[0]

        file_count = conn.execute(
            "SELECT COUNT(*) FROM repository_files WHERE repository_id = ?",
            (repo_id,),
        ).fetchone()[0]

    return {
        "status": "success",
        "data": {
            "repository_id": repo_id,
            "name": repo["name"],
            "total_files": file_count,
            "total_chunks": chunk_count,
            "conversations_count": conv_count,
            "languages": repo["languages_json"],
            "last_indexed_at": repo["last_indexed_at"],
        },
    }


@router.get("/usage/")
@router.get("/usage")
def get_usage_stats(
    days: int = Query(7, ge=1, le=90),
    current_user: dict[str, Any] = Depends(get_current_user),
):
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT date(created_at) as log_date,
                   COUNT(*) as queries_count,
                   SUM(tokens_used) as tokens_used
            FROM query_logs
            WHERE user_id = ?
            GROUP BY date(created_at)
            ORDER BY log_date DESC
            LIMIT ?
            """,
            (current_user["id"], days),
        ).fetchall()

        stats = [
            {
                "date": r["log_date"],
                "queries_count": r["queries_count"],
                "tokens_used": r["tokens_used"] or 0,
            }
            for r in rows
        ]

    return {"status": "success", "data": stats}


@router.get("/activity/")
@router.get("/activity")
def get_user_activity(current_user: dict[str, Any] = Depends(get_current_user)):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM query_logs WHERE user_id = ? ORDER BY created_at DESC LIMIT 20",
            (current_user["id"],),
        ).fetchall()

        activities = [
            {
                "id": r["id"],
                "type": r["query_type"],
                "description": r["query_text"][:80],
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    return {"status": "success", "data": activities}
