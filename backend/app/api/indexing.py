"""Indexing jobs status and control endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from backend.app.dependencies import get_current_user
from backend.core.database import get_db

router = APIRouter(prefix="/indexing", tags=["Indexing"])


@router.get("/jobs/{job_id}/")
@router.get("/jobs/{job_id}")
def get_indexing_job_status(
    job_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    with get_db() as conn:
        job = conn.execute(
            """
            SELECT j.*, r.owner_id
            FROM indexing_jobs j
            JOIN repositories r ON j.repository_id = r.id
            WHERE j.id = ? AND r.owner_id = ?
            """,
            (job_id, current_user["id"]),
        ).fetchone()

        if not job:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Indexing job not found.",
            )

        data = {
            "id": job["id"],
            "repository_id": job["repository_id"],
            "status": job["status"],
            "job_type": job["job_type"],
            "progress_percent": float(job["progress_percent"] or 0.0),
            "total_files": job["total_files"] or 0,
            "processed_files": job["processed_files"] or 0,
            "failed_files": job["failed_files"] or 0,
            "started_at": job["started_at"],
            "completed_at": job["completed_at"],
        }

    return {"status": "success", "data": data}


@router.get("/jobs/")
@router.get("/jobs")
def list_indexing_jobs(
    repository_id: str | None = None,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    sql = """
        SELECT j.*
        FROM indexing_jobs j
        JOIN repositories r ON j.repository_id = r.id
        WHERE r.owner_id = ?
    """
    params: list[Any] = [current_user["id"]]
    if repository_id:
        sql += " AND j.repository_id = ?"
        params.append(repository_id)
    sql += " ORDER BY j.started_at DESC LIMIT 50"

    with get_db() as conn:
        rows = conn.execute(sql, params).fetchall()
        jobs = [
            {
                "id": r["id"],
                "repository_id": r["repository_id"],
                "status": r["status"],
                "job_type": r["job_type"],
                "progress_percent": float(r["progress_percent"] or 0.0),
                "total_files": r["total_files"] or 0,
                "processed_files": r["processed_files"] or 0,
                "failed_files": r["failed_files"] or 0,
                "started_at": r["started_at"],
                "completed_at": r["completed_at"],
            }
            for r in rows
        ]

    return {"status": "success", "data": jobs, "results": jobs}
