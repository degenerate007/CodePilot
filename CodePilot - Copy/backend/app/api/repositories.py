"""Repository management and indexing endpoints."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status

from backend.app.dependencies import get_current_user
from backend.app.schemas import (
    RepositoryCreateRequest,
    RepositoryUpdateRequest,
)
from backend.core.chunking.chunker import CodeChunker
from backend.core.database import get_db
from backend.core.ingestion.repository_ingest import RepositoryIngester
from backend.core.retrieval.embedder import SentenceTransformersEmbedder
from backend.core.retrieval.vector_store import SQLiteVectorStore

router = APIRouter(prefix="/repositories", tags=["Repositories"])


def _repo_to_response(row: dict[str, Any]) -> dict[str, Any]:
    langs = {}
    if row.get("languages_json"):
        try:
            langs = json.loads(row["languages_json"])
        except Exception:
            langs = {}

    return {
        "id": row["id"],
        "name": row["name"],
        "description": row.get("description", "") or "",
        "source_type": row.get("source_type", "upload") or "upload",
        "github_url": row.get("github_url", "") or "",
        "default_branch": row.get("default_branch", "main") or "main",
        "status": row.get("status", "pending") or "pending",
        "total_files": row.get("total_files", 0) or 0,
        "total_chunks": row.get("total_chunks", 0) or 0,
        "total_size_bytes": row.get("total_size_bytes", 0) or 0,
        "languages": langs,
        "last_indexed_at": row.get("last_indexed_at"),
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
    }


def create_indexing_job(repo_id: str, total_files: int, job_type: str = "full") -> str:
    """Create a new record in indexing_jobs and return its id."""
    job_id = str(uuid.uuid4())
    now = datetime.now(UTC).isoformat()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO indexing_jobs (
                id, repository_id, status, job_type, progress_percent,
                total_files, processed_files, failed_files, started_at
            ) VALUES (?, ?, 'running', ?, 0.0, ?, 0, 0, ?)
            """,
            (job_id, repo_id, job_type, total_files, now),
        )
        conn.commit()
    return job_id


def index_files_for_repository(
    repo_id: str,
    raw_files: list[Any],
    commits: list[Any] | None = None,
    incremental: bool = False,
    job_id: str | None = None,
) -> None:
    """Helper to chunk, embed, and store indexed files and commits for a repository."""
    chunker = CodeChunker()
    embedder = SentenceTransformersEmbedder()
    vector_store = SQLiteVectorStore()

    all_new_chunks = []
    lang_counts: dict[str, int] = {}
    total_size = 0
    now = datetime.now(UTC).isoformat()
    processed_count = 0

    with get_db() as conn:
        cursor = conn.cursor()

        if incremental:
            # Load existing file hashes
            existing_rows = cursor.execute(
                "SELECT file_path, content_hash FROM repository_files WHERE repository_id = ?",
                (repo_id,),
            ).fetchall()
            existing_map = {r["file_path"]: r["content_hash"] for r in existing_rows}
            incoming_paths = {rf.path for rf in raw_files}

            # Delete removed files
            deleted_paths = set(existing_map.keys()) - incoming_paths
            for dp in deleted_paths:
                cursor.execute("DELETE FROM repository_files WHERE repository_id = ? AND file_path = ?", (repo_id, dp))
                cursor.execute("DELETE FROM code_chunks WHERE repository_id = ? AND file_path = ?", (repo_id, dp))

            for rf in raw_files:
                total_size += rf.size_bytes
                lang = rf.language or "other"
                lang_counts[lang] = lang_counts.get(lang, 0) + 1
                line_count = len(rf.content.splitlines())

                # If file exists and hash is identical, skip re-chunking
                if rf.path in existing_map and existing_map[rf.path] == rf.content_hash:
                    processed_count += 1
                    continue

                # File is new or changed: delete previous chunks if any
                cursor.execute("DELETE FROM repository_files WHERE repository_id = ? AND file_path = ?", (repo_id, rf.path))
                cursor.execute("DELETE FROM code_chunks WHERE repository_id = ? AND file_path = ?", (repo_id, rf.path))

                file_id = str(uuid.uuid4())
                cursor.execute(
                    """
                    INSERT INTO repository_files (
                        id, repository_id, file_path, file_name, language,
                        size_bytes, content_hash, line_count, content, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        file_id,
                        repo_id,
                        rf.path,
                        os.path.basename(rf.path),
                        rf.language,
                        rf.size_bytes,
                        rf.content_hash,
                        line_count,
                        rf.content,
                        now,
                        now,
                    ),
                )

                file_chunks = chunker.chunk_file(rf)
                for c in file_chunks:
                    c.extra["repo_id"] = repo_id
                all_new_chunks.extend(file_chunks)
                processed_count += 1
        else:
            # Full re-index: clear existing repository files & chunks
            cursor.execute("DELETE FROM repository_files WHERE repository_id = ?", (repo_id,))
            cursor.execute("DELETE FROM code_chunks WHERE repository_id = ?", (repo_id,))

            for rf in raw_files:
                file_id = str(uuid.uuid4())
                total_size += rf.size_bytes
                lang = rf.language or "other"
                lang_counts[lang] = lang_counts.get(lang, 0) + 1
                line_count = len(rf.content.splitlines())

                cursor.execute(
                    """
                    INSERT INTO repository_files (
                        id, repository_id, file_path, file_name, language,
                        size_bytes, content_hash, line_count, content, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        file_id,
                        repo_id,
                        rf.path,
                        os.path.basename(rf.path),
                        rf.language,
                        rf.size_bytes,
                        rf.content_hash,
                        line_count,
                        rf.content,
                        now,
                        now,
                    ),
                )

                file_chunks = chunker.chunk_file(rf)
                for c in file_chunks:
                    c.extra["repo_id"] = repo_id
                all_new_chunks.extend(file_chunks)
                processed_count += 1

        # Process git commits if provided
        if commits:
            for rc in commits:
                commit_chunk = chunker.chunk_commit(rc)
                commit_chunk.extra["repo_id"] = repo_id
                all_new_chunks.append(commit_chunk)

        conn.commit()

    # Generate embeddings and store
    if all_new_chunks:
        texts = [c.text for c in all_new_chunks]
        embeddings = embedder.embed(texts)
        vector_store.upsert(all_new_chunks, embeddings)

    # Update repo stats and indexing job
    with get_db() as conn:
        total_chunks = conn.execute("SELECT COUNT(*) FROM code_chunks WHERE repository_id = ?", (repo_id,)).fetchone()[0]
        total_files = conn.execute("SELECT COUNT(*) FROM repository_files WHERE repository_id = ?", (repo_id,)).fetchone()[0]

        conn.execute(
            """
            UPDATE repositories SET
                status = 'ready',
                total_files = ?,
                total_chunks = ?,
                total_size_bytes = ?,
                languages_json = ?,
                last_indexed_at = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                total_files,
                total_chunks,
                total_size,
                json.dumps(lang_counts),
                now,
                now,
                repo_id,
            ),
        )

        if job_id:
            conn.execute(
                """
                UPDATE indexing_jobs SET
                    status = 'completed',
                    progress_percent = 100.0,
                    processed_files = ?,
                    completed_at = ?
                WHERE id = ?
                """,
                (processed_count, now, job_id),
            )

        conn.commit()


@router.get("/")
@router.get("")
def list_repositories(
    status_filter: str | None = Query(None, alias="status"),
    search: str | None = None,
    ordering: str = "-created_at",
    current_user: dict[str, Any] = Depends(get_current_user),
):
    sql = "SELECT * FROM repositories WHERE owner_id = ?"
    params: list[Any] = [current_user["id"]]

    if status_filter:
        sql += " AND status = ?"
        params.append(status_filter)

    if search:
        sql += " AND name LIKE ?"
        params.append(f"%{search}%")

    # Ordering
    if ordering == "name":
        sql += " ORDER BY name ASC"
    elif ordering == "-name":
        sql += " ORDER BY name DESC"
    elif ordering == "created_at":
        sql += " ORDER BY created_at ASC"
    else:
        sql += " ORDER BY created_at DESC"

    with get_db() as conn:
        rows = conn.execute(sql, params).fetchall()
        repos = [_repo_to_response(dict(r)) for r in rows]

    return {
        "status": "success",
        "count": len(repos),
        "results": repos,
        "data": repos,
    }


@router.post("/", status_code=status.HTTP_201_CREATED)
@router.post("", status_code=status.HTTP_201_CREATED)
def create_repository(
    payload: RepositoryCreateRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    repo_id = str(uuid.uuid4())
    now = datetime.now(UTC).isoformat()

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO repositories (
                id, owner_id, name, description, source_type,
                github_url, default_branch, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
            """,
            (
                repo_id,
                current_user["id"],
                payload.name.strip(),
                payload.description.strip(),
                payload.source_type,
                payload.github_url.strip(),
                payload.default_branch,
                now,
                now,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM repositories WHERE id = ?", (repo_id,)).fetchone()
        repo_data = _repo_to_response(dict(row))

    return {
        "status": "success",
        "data": repo_data,
        "message": "Repository created successfully.",
    }


@router.get("/{repo_id}/")
@router.get("/{repo_id}")
def get_repository(repo_id: str, current_user: dict[str, Any] = Depends(get_current_user)):
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM repositories WHERE id = ? AND owner_id = ?",
            (repo_id, current_user["id"]),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
        repo_data = _repo_to_response(dict(row))

    return {"status": "success", "data": repo_data}


@router.patch("/{repo_id}/")
@router.patch("/{repo_id}")
def update_repository(
    repo_id: str,
    payload: RepositoryUpdateRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    updates = []
    params = []

    if payload.name is not None:
        updates.append("name = ?")
        params.append(payload.name.strip())
    if payload.description is not None:
        updates.append("description = ?")
        params.append(payload.description.strip())

    if updates:
        updates.append("updated_at = ?")
        params.append(datetime.now(UTC).isoformat())
        params.extend([repo_id, current_user["id"]])

        with get_db() as conn:
            conn.execute(
                f"UPDATE repositories SET {', '.join(updates)} WHERE id = ? AND owner_id = ?",
                params,
            )
            conn.commit()

    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM repositories WHERE id = ? AND owner_id = ?",
            (repo_id, current_user["id"]),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
        repo_data = _repo_to_response(dict(row))

    return {"status": "success", "data": repo_data}


@router.delete("/{repo_id}/", status_code=status.HTTP_204_NO_CONTENT)
@router.delete("/{repo_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_repository(repo_id: str, current_user: dict[str, Any] = Depends(get_current_user)):
    with get_db() as conn:
        row = conn.execute(
            "SELECT id FROM repositories WHERE id = ? AND owner_id = ?",
            (repo_id, current_user["id"]),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")

        conn.execute("DELETE FROM repositories WHERE id = ?", (repo_id,))
        conn.commit()
    return None


@router.post("/{repo_id}/reindex/")
@router.post("/{repo_id}/reindex")
def reindex_repository(
    repo_id: str,
    incremental: bool = Query(False),
    current_user: dict[str, Any] = Depends(get_current_user),
):
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM repositories WHERE id = ? AND owner_id = ?",
            (repo_id, current_user["id"]),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")

        # Re-fetch files stored in repository_files
        file_rows = conn.execute(
            "SELECT file_path, language, content, size_bytes FROM repository_files WHERE repository_id = ?",
            (repo_id,),
        ).fetchall()

    from backend.core.models import RawFile, hash_content

    raw_files = [
        RawFile(
            repo_id=repo_id,
            path=r["file_path"],
            content=r["content"],
            language=r["language"],
            size_bytes=r["size_bytes"],
            content_hash=hash_content(r["content"]),
        )
        for r in file_rows
    ]

    job_id = create_indexing_job(
        repo_id,
        total_files=len(raw_files),
        job_type="incremental" if incremental else "full",
    )
    index_files_for_repository(
        repo_id,
        raw_files,
        incremental=incremental,
        job_id=job_id,
    )

    return {
        "status": "success",
        "message": "Re-indexing started.",
        "data": {"repository_id": repo_id, "status": "ready", "job_id": job_id},
    }


@router.get("/{repo_id}/analytics/")
@router.get("/{repo_id}/analytics")
def get_repository_analytics_alias(
    repo_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    from backend.app.api.analytics import get_repository_analytics

    return get_repository_analytics(repo_id=repo_id, current_user=current_user)


@router.get("/{repo_id}/files/")
@router.get("/{repo_id}/files")
def list_repository_files(
    repo_id: str,
    path: str = "",
    language: str | None = None,
    search: str | None = None,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    with get_db() as conn:
        repo = conn.execute(
            "SELECT id FROM repositories WHERE id = ? AND owner_id = ?",
            (repo_id, current_user["id"]),
        ).fetchone()
        if not repo:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")

        sql = "SELECT id, file_path, file_name, language, size_bytes, line_count FROM repository_files WHERE repository_id = ?"
        params: list[Any] = [repo_id]

        if path:
            sql += " AND file_path LIKE ?"
            params.append(f"{path}%")
        if language:
            sql += " AND language = ?"
            params.append(language)
        if search:
            sql += " AND file_name LIKE ?"
            params.append(f"%{search}%")

        sql += " ORDER BY file_path ASC"
        rows = conn.execute(sql, params).fetchall()

        files = [
            {
                "id": r["id"],
                "file_path": r["file_path"],
                "file_name": r["file_name"],
                "language": r["language"],
                "size_bytes": r["size_bytes"],
                "line_count": r["line_count"],
            }
            for r in rows
        ]

    return {"status": "success", "results": files, "data": files}


@router.get("/{repo_id}/files/{file_id}/content/")
@router.get("/{repo_id}/files/{file_id}/content")
def get_file_content(
    repo_id: str,
    file_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    with get_db() as conn:
        repo = conn.execute(
            "SELECT id FROM repositories WHERE id = ? AND owner_id = ?",
            (repo_id, current_user["id"]),
        ).fetchone()
        if not repo:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")

        row = conn.execute(
            "SELECT * FROM repository_files WHERE id = ? AND repository_id = ?",
            (file_id, repo_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found.")

    return {
        "status": "success",
        "data": {
            "id": row["id"],
            "file_path": row["file_path"],
            "content": row["content"],
            "language": row["language"],
            "line_count": row["line_count"],
        },
    }


@router.post("/upload/", status_code=status.HTTP_201_CREATED)
@router.post("/upload", status_code=status.HTTP_201_CREATED)
def upload_repository(
    name: str = Form(...),
    description: str = Form(""),
    file: UploadFile = File(...),
    current_user: dict[str, Any] = Depends(get_current_user),
):
    if not file.filename:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No file provided.")

    allowed = (".zip", ".tar", ".tar.gz", ".tgz")
    if not file.filename.lower().endswith(allowed):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file type. Allowed: {', '.join(allowed)}",
        )

    repo_id = str(uuid.uuid4())
    now = datetime.now(UTC).isoformat()

    # Save temp archive
    temp_dir = tempfile.mkdtemp(prefix=f"codepilot_upload_{repo_id}_")
    archive_path = Path(temp_dir) / file.filename

    try:
        with open(archive_path, "wb") as f:
            shutil.copyfileobj(file.file, f)

        # Ingest archive
        ingester = RepositoryIngester()
        raw_files = ingester.extract_and_ingest_archive(archive_path, repo_id=repo_id)

        # Create repo record
        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO repositories (
                    id, owner_id, name, description, source_type,
                    status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'upload', 'indexing', ?, ?)
                """,
                (repo_id, current_user["id"], name.strip(), description.strip(), now, now),
            )
            conn.commit()

        # Chunk, embed, index with job tracking
        job_id = create_indexing_job(repo_id, total_files=len(raw_files), job_type="full")
        index_files_for_repository(repo_id, raw_files, job_id=job_id)

        with get_db() as conn:
            row = conn.execute("SELECT * FROM repositories WHERE id = ?", (repo_id,)).fetchone()
            repo_data = _repo_to_response(dict(row))

        return {
            "status": "success",
            "data": repo_data,
            "message": "Repository uploaded and indexed successfully.",
        }

    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to process archive: {str(e)}",
        ) from e
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
