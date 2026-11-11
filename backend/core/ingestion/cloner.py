"""Shallow GitHub clone used by FastAPI import and reindex."""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path

from git import GitCommandError, Repo

from backend.core.models import RawCommit

logger = logging.getLogger(__name__)


def authenticated_clone_url(github_url: str, token: str | None = None) -> str:
    url = github_url.strip().rstrip("/")
    clone_url = url if url.endswith(".git") else f"{url}.git"
    if token and clone_url.startswith("https://"):
        return clone_url.replace("https://", f"https://x-access-token:{token}@", 1)
    return clone_url


def clone_github_repository(
    github_url: str,
    dest: str | Path,
    branch: str = "main",
    token: str | None = None,
    depth: int = 1,
) -> Path:
    """Shallow-clone a GitHub repository into dest. Raises ValueError on failure."""
    dest_path = Path(dest)
    if dest_path.exists():
        shutil.rmtree(dest_path, ignore_errors=True)
    dest_path.parent.mkdir(parents=True, exist_ok=True)

    clone_url = authenticated_clone_url(github_url, token)
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        Repo.clone_from(
            clone_url,
            str(dest_path),
            depth=depth,
            branch=branch or "main",
            single_branch=True,
            env=env,
        )
        return dest_path
    except GitCommandError:
        if dest_path.exists():
            shutil.rmtree(dest_path, ignore_errors=True)
        try:
            Repo.clone_from(
                clone_url,
                str(dest_path),
                depth=depth,
                single_branch=True,
                env=env,
            )
            return dest_path
        except GitCommandError as exc:
            if dest_path.exists():
                shutil.rmtree(dest_path, ignore_errors=True)
            logger.error("Git clone failed for %s: %s", github_url, exc)
            raise ValueError(f"Failed to clone repository: {github_url}") from exc


def extract_git_commits(
    repo_dir: str | Path,
    repo_id: str,
    max_commits: int = 50,
) -> list[RawCommit]:
    """Extract recent commits from a local git repository."""
    commits: list[RawCommit] = []
    path = Path(repo_dir)
    if not (path / ".git").exists():
        return []

    try:
        repo = Repo(str(path))
        for commit in list(repo.iter_commits(max_count=max_commits)):
            diff_text = ""
            try:
                if commit.parents:
                    diffs = commit.diff(commit.parents[0], create_patch=True)
                    diff_text = "\n".join(
                        d.diff.decode("utf-8", errors="replace")
                        for d in diffs
                        if hasattr(d, "diff") and d.diff
                    )
            except Exception:
                diff_text = ""

            files = list(commit.stats.files.keys()) if hasattr(commit, "stats") else []
            commits.append(
                RawCommit(
                    repo_id=repo_id,
                    commit_hash=commit.hexsha,
                    author=str(commit.author),
                    date=commit.committed_datetime.isoformat(),
                    message=commit.message.strip(),
                    files=files,
                    diff=diff_text[:5000],
                    is_merge=len(commit.parents) > 1,
                    parent_hashes=[p.hexsha for p in commit.parents],
                )
            )
    except Exception as exc:
        logger.debug("Failed to extract git commits for %s: %s", repo_dir, exc)

    return commits
