"""GitHub integration and OAuth endpoints."""

from __future__ import annotations

import json
import logging
import secrets
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status

from backend.app.api.repositories import create_indexing_job, index_files_for_repository
from backend.app.dependencies import get_current_user
from backend.core.config import get_settings
from backend.core.database import get_db
from backend.core.ingestion.cloner import clone_github_repository, extract_git_commits
from backend.core.ingestion.repository_ingest import RepositoryIngester
from backend.core.security import decrypt_value, encrypt_value, verify_github_webhook_signature

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/github", tags=["GitHub"])

GITHUB_AUTH_URL = "https://github.com/login/oauth/authorize"
GITHUB_TOKEN_URL = "https://github.com/login/oauth/access_token"
GITHUB_USER_URL = "https://api.github.com/user"
GITHUB_REPOS_URL = "https://api.github.com/user/repos"


def _create_notification(user_id: str, ntype: str, title: str, message: str) -> None:
    now = datetime.now(UTC).isoformat()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO notifications (
                id, user_id, notification_type, title, message, is_read, metadata_json, created_at
            ) VALUES (?, ?, ?, ?, ?, 0, '{}', ?)
            """,
            (str(uuid.uuid4()), user_id, ntype, title, message, now),
        )
        conn.commit()


def _exchange_code_for_token(code: str) -> str | None:
    settings = get_settings()
    if not settings.github_client_id or not settings.github_client_secret:
        return f"mock-token-{code}"
    try:
        response = httpx.post(
            GITHUB_TOKEN_URL,
            data={
                "client_id": settings.github_client_id,
                "client_secret": settings.github_client_secret,
                "code": code,
            },
            headers={"Accept": "application/json"},
            timeout=15.0,
        )
        response.raise_for_status()
        data = response.json()
        if "error" in data:
            logger.error("GitHub OAuth error: %s", data.get("error_description"))
            return None
        return data.get("access_token")
    except httpx.HTTPError:
        logger.exception("GitHub OAuth token exchange failed")
        return None


def _get_github_user(access_token: str) -> dict[str, Any] | None:
    if access_token.startswith("mock-token"):
        return {"id": "0", "login": "github-user", "avatar_url": ""}
    try:
        response = httpx.get(
            GITHUB_USER_URL,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/vnd.github.v3+json",
            },
            timeout=15.0,
        )
        response.raise_for_status()
        data = response.json()
        return {
            "id": str(data["id"]),
            "login": data["login"],
            "avatar_url": data.get("avatar_url", ""),
        }
    except httpx.HTTPError:
        logger.exception("Failed to fetch GitHub user")
        return None


def _list_live_repos(access_token: str, page: int, per_page: int) -> list[dict[str, Any]]:
    response = httpx.get(
        GITHUB_REPOS_URL,
        params={
            "page": page,
            "per_page": per_page,
            "sort": "updated",
            "direction": "desc",
            "type": "owner",
        },
        headers={
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/vnd.github.v3+json",
        },
        timeout=15.0,
    )
    response.raise_for_status()
    return [
        {
            "id": repo["id"],
            "name": repo["name"],
            "full_name": repo["full_name"],
            "description": repo.get("description", ""),
            "language": repo.get("language", ""),
            "private": repo["private"],
            "default_branch": repo.get("default_branch", "main"),
            "html_url": repo["html_url"],
            "clone_url": repo["clone_url"],
            "already_imported": False,
        }
        for repo in response.json()
    ]


def _clone_and_index(repo_id: str, github_url: str, branch: str, token: str | None) -> None:
    settings = get_settings()
    dest = Path(settings.repos_path) / repo_id
    try:
        clone_github_repository(github_url, dest, branch=branch, token=token, depth=settings.clone_depth)
        ingester = RepositoryIngester()
        raw_files = ingester.ingest_directory(dest, repo_id=repo_id)
        commits = extract_git_commits(dest, repo_id=repo_id, max_commits=30)
        job_id = create_indexing_job(repo_id, total_files=len(raw_files), job_type="full")
        index_files_for_repository(repo_id, raw_files, commits=commits, job_id=job_id)
    except Exception:
        with get_db() as conn:
            conn.execute(
                "UPDATE repositories SET status = 'error', updated_at = ? WHERE id = ?",
                (datetime.now(UTC).isoformat(), repo_id),
            )
            conn.commit()
        raise


@router.get("/oauth/")
@router.get("/oauth")
def github_oauth_init(current_user: dict[str, Any] = Depends(get_current_user)):
    settings = get_settings()
    state = secrets.token_urlsafe(32)
    client_id = settings.github_client_id or "MOCK_CLIENT_ID"
    params = {
        "client_id": client_id,
        "scope": "repo read:user user:email",
        "state": state,
    }
    return {
        "status": "success",
        "data": {
            "authorization_url": f"{GITHUB_AUTH_URL}?{urlencode(params)}",
            "state": state,
        },
    }


@router.post("/callback/")
@router.post("/callback")
def github_oauth_callback(
    payload: dict[str, Any],
    current_user: dict[str, Any] = Depends(get_current_user),
):
    code = payload.get("code")
    if not code:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Authorization code is required.")

    access_token = _exchange_code_for_token(code)
    if not access_token:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Failed to authenticate with GitHub.")

    user_info = _get_github_user(access_token)
    username = payload.get("username") or (user_info or {}).get("login") or "github-user"
    encrypted = encrypt_value(access_token)

    with get_db() as conn:
        conn.execute(
            "UPDATE users SET github_username = ?, github_access_token = ? WHERE id = ?",
            (username, encrypted, current_user["id"]),
        )
        conn.commit()

    return {
        "status": "success",
        "data": {
            "github_username": username,
            "connected": True,
        },
        "message": "GitHub account connected successfully.",
    }


@router.post("/disconnect/")
@router.post("/disconnect")
def github_disconnect(current_user: dict[str, Any] = Depends(get_current_user)):
    with get_db() as conn:
        conn.execute(
            "UPDATE users SET github_username = '', github_access_token = '' WHERE id = ?",
            (current_user["id"],),
        )
        conn.commit()
    return {"status": "success", "message": "GitHub account disconnected."}


@router.get("/repos/")
@router.get("/repos")
def list_github_repos(
    page: int = Query(1, ge=1),
    per_page: int = Query(30, ge=1, le=100),
    current_user: dict[str, Any] = Depends(get_current_user),
):
    stored = current_user.get("github_access_token") or ""
    token = decrypt_value(stored)
    username = current_user.get("github_username") or "user"

    if not token or token.startswith("mock-token"):
        repos = [
            {
                "id": 101,
                "name": "example-repo",
                "full_name": f"{username}/example-repo",
                "description": "Demo repository for CodePilot AI",
                "language": "Python",
                "private": False,
                "default_branch": "main",
                "html_url": "https://github.com/example/example-repo",
                "already_imported": False,
            }
        ]
        return {"status": "success", "data": {"repositories": repos}}

    try:
        repos = _list_live_repos(token, page, per_page)
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to list GitHub repositories.",
        ) from exc

    with get_db() as conn:
        imported = {
            row["github_url"]
            for row in conn.execute(
                "SELECT github_url FROM repositories WHERE owner_id = ? AND github_url != ''",
                (current_user["id"],),
            ).fetchall()
        }
    for repo in repos:
        repo["already_imported"] = repo.get("html_url") in imported

    return {"status": "success", "data": {"repositories": repos}}


@router.post("/import/")
@router.post("/import")
def import_github_repo(
    payload: dict[str, Any],
    current_user: dict[str, Any] = Depends(get_current_user),
):
    url = payload.get("github_url") or payload.get("url")
    if not url:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="GitHub URL is required.")

    repo_name = payload.get("name") or url.rstrip("/").split("/")[-1]
    branch = payload.get("branch") or "main"
    repo_id = str(uuid.uuid4())
    now = datetime.now(UTC).isoformat()
    token = decrypt_value(current_user.get("github_access_token") or "") or None

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO repositories (
                id, owner_id, name, description, source_type, github_url, default_branch, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'github', ?, ?, 'indexing', ?, ?)
            """,
            (repo_id, current_user["id"], repo_name, "Imported from GitHub", url, branch, now, now),
        )
        conn.commit()

    try:
        _clone_and_index(repo_id, url, branch, token)
    except Exception as exc:
        _create_notification(
            current_user["id"],
            "indexing_failed",
            "GitHub import failed",
            f"Failed to import {repo_name}: {exc}",
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to import repository: {exc}",
        ) from exc

    _create_notification(
        current_user["id"],
        "repository_added",
        "Repository imported",
        f"{repo_name} was imported from GitHub and indexed.",
    )

    with get_db() as conn:
        row = conn.execute("SELECT status FROM repositories WHERE id = ?", (repo_id,)).fetchone()
        repo_status = row["status"] if row else "ready"

    return {
        "status": "success",
        "data": {
            "id": repo_id,
            "name": repo_name,
            "status": repo_status,
        },
        "message": "Repository import started.",
    }


@router.post("/webhook/")
@router.post("/webhook")
async def github_webhook(
    request: Request,
    x_hub_signature_256: str | None = Header(default=None),
    x_github_event: str = Header(default=""),
):
    settings = get_settings()
    body = await request.body()
    if not verify_github_webhook_signature(body, x_hub_signature_256, settings.github_webhook_secret):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid webhook signature.")

    payload: dict[str, Any] = {}
    try:
        payload = json.loads(body.decode("utf-8") or "{}")
    except Exception:
        payload = {}

    if x_github_event == "push":
        repo_payload = payload.get("repository") or {}
        html_url = (repo_payload.get("html_url") or "").rstrip("/")
        if html_url:
            with get_db() as conn:
                row = conn.execute(
                    "SELECT id, owner_id, github_url, default_branch FROM repositories WHERE github_url = ?",
                    (html_url,),
                ).fetchone()
            if row:
                with get_db() as conn:
                    token_row = conn.execute(
                        "SELECT github_access_token FROM users WHERE id = ?",
                        (row["owner_id"],),
                    ).fetchone()
                token = decrypt_value(token_row["github_access_token"]) if token_row else None
                dest = Path(get_settings().repos_path) / row["id"]
                shutil.rmtree(dest, ignore_errors=True)
                try:
                    _clone_and_index(row["id"], row["github_url"], row["default_branch"] or "main", token)
                except Exception:
                    logger.exception("Webhook reindex failed for %s", row["id"])

    return {"status": "success", "message": "Webhook received."}
