"""Advanced tests for query router, citation verification, JS/TS/MD chunking, indexing jobs, and reranking."""

from __future__ import annotations

import contextlib
import io
import zipfile

import pytest
from starlette.testclient import TestClient

from backend.app.generation.citation import CitationVerifier, verify_answer_citations
from backend.app.main import app
from backend.app.router import QueryRouter, QueryType, route_query
from backend.core.chunking.chunker import CodeChunker
from backend.core.database import get_db, init_db
from backend.core.models import Chunk, RawCommit, RawFile, hash_content
from backend.core.retrieval.hybrid import CrossEncoderReranker


@pytest.fixture(scope="module")
def client():
    init_db()
    with TestClient(app, raise_server_exceptions=True) as c:
        yield c


@pytest.fixture(autouse=True)
def setup_database():
    init_db()
    with get_db() as conn:
        for tbl in [
            "messages",
            "conversations",
            "code_chunks",
            "repository_files",
            "indexing_jobs",
            "repositories",
            "notifications",
            "query_logs",
            "blacklisted_tokens",
            "users",
        ]:
            with contextlib.suppress(Exception):
                conn.execute(f"DELETE FROM {tbl}")
        conn.commit()


def test_query_router_heuristic_classification():
    router = QueryRouter()

    # History queries
    assert router.classify("Show me the recent commits") == QueryType.HISTORY
    assert router.classify("Who changed the auth middleware last week?") == QueryType.HISTORY
    assert router.classify("git log for repository") == QueryType.HISTORY

    # Docs queries
    assert router.classify("Where is the README and how to install?") == QueryType.DOCS
    assert router.classify("What are the prerequisites in the documentation?") == QueryType.DOCS

    # Code queries
    assert router.classify("How does the login function validate passwords?") == QueryType.CODE
    assert router.classify("Fix the syntax error in the database query method") == QueryType.CODE

    # Convenience function
    assert route_query("git blame auth.py") == QueryType.HISTORY


def test_citation_verification():
    chunks = [
        Chunk(
            chunk_id="chunk1",
            chunk_type="code",
            text="def authenticate(): pass",
            file_path="src/auth/service.py",
            language="python",
            symbol_name="authenticate",
            parent_class=None,
            start_line=10,
            end_line=20,
            commit_hash=None,
            date=None,
            content_hash="h1",
        ),
        Chunk(
            chunk_id="chunk2",
            chunk_type="code",
            text="class Database: pass",
            file_path="src/db/connection.py",
            language="python",
            symbol_name="Database",
            parent_class=None,
            start_line=1,
            end_line=30,
            commit_hash=None,
            date=None,
            content_hash="h2",
        ),
    ]

    # Test answer citing valid and hallucinated files
    answer = (
        "As seen in `src/auth/service.py` (lines 10-20), authentication is handled here.\n"
        "Also check `connection.py` for database setup.\n"
        "However, `nonexistent/fake_file.py` does not exist in context."
    )

    verifier = CitationVerifier()
    res = verifier.verify(answer, chunks)

    assert res.verified_count >= 2
    assert res.unverified_count >= 1
    assert 0.0 < res.precision < 1.0

    # Test clean answer
    clean_answer = "Authentication is implemented in `service.py`."
    clean_res = verify_answer_citations(clean_answer, chunks)
    assert clean_res.verified_count >= 1
    assert clean_res.unverified_count == 0
    assert clean_res.precision == 1.0


def test_chunker_javascript_typescript():
    chunker = CodeChunker()

    js_code = """
export function calculateSum(a: number, b: number): number {
    return a + b;
}

export const multiply = (x: number, y: number) => {
    return x * y;
};

export class MathOperations {
    subtract(a: number, b: number): number {
        return a - b;
    }
}
"""
    raw_file = RawFile(
        repo_id="repo1",
        path="src/math.ts",
        content=js_code,
        language="typescript",
        size_bytes=len(js_code),
        content_hash=hash_content(js_code),
    )

    chunks = chunker.chunk_file(raw_file)
    assert len(chunks) >= 3

    symbols = [c.symbol_name for c in chunks if c.symbol_name]
    assert "calculateSum" in symbols
    assert "multiply" in symbols
    assert any("subtract" in s for s in symbols)


def test_chunker_markdown_headings():
    chunker = CodeChunker()

    md_content = """# CodePilot AI

Welcome to CodePilot AI.

## Installation

Run npm install to install dependencies.

### Prerequisites

You need Node.js 20 and Python 3.12.

## API Documentation

Here is the API overview.
"""
    raw_file = RawFile(
        repo_id="repo1",
        path="README.md",
        content=md_content,
        language="markdown",
        size_bytes=len(md_content),
        content_hash=hash_content(md_content),
    )

    chunks = chunker.chunk_file(raw_file)
    assert len(chunks) >= 3
    assert all(c.chunk_type == "doc" for c in chunks)
    assert any("Installation > Prerequisites" in (c.symbol_name or "") for c in chunks)


def test_chunker_commit():
    chunker = CodeChunker()
    commit = RawCommit(
        repo_id="repo1",
        commit_hash="a1b2c3d4e5f67890",
        author="Developer <dev@example.com>",
        date="2026-10-31T12:00:00Z",
        message="feat: implement hybrid search with BM25 and RRF",
        files=["src/search.py", "tests/test_search.py"],
        diff="+ def hybrid_search(): pass",
    )

    c = chunker.chunk_commit(commit)
    assert c.chunk_type == "commit"
    assert c.commit_hash == "a1b2c3d4e5f67890"
    assert "hybrid search" in c.text
    assert "src/search.py" in c.text


def test_cross_encoder_reranker():
    reranker = CrossEncoderReranker()
    query = "database connection pool"
    texts = [
        "This file configures the PostgreSQL database connection pool and pool size.",
        "Unrelated CSS styles for dark mode button components.",
        "User authentication and JWT token verification handler.",
    ]
    scores = reranker.score(query, texts)
    assert len(scores) == 3
    # The database text should score highest
    assert scores[0] > scores[1]


def test_indexing_job_api_and_incremental_reindex(client):
    # Register user
    reg_resp = client.post(
        "/api/v1/auth/register",
        json={"email": "indexer_user@example.com", "password": "Password123!"},
    )
    token = reg_resp.json()["data"]["access"]
    headers = {"Authorization": f"Bearer {token}"}

    # Upload repo with code
    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("app.py", "def run():\n    return 'OK'\n")
        zf.writestr("docs.md", "# Guide\nThis is a user guide.\n")
    zip_buf.seek(0)

    upload_resp = client.post(
        "/api/v1/repositories/upload/",
        data={"name": "indexed-repo"},
        files={"file": ("repo.zip", zip_buf, "application/zip")},
        headers=headers,
    )
    assert upload_resp.status_code == 201
    repo_id = upload_resp.json()["data"]["id"]

    # Reindex with incremental=True
    reindex_resp = client.post(
        f"/api/v1/repositories/{repo_id}/reindex/?incremental=true",
        headers=headers,
    )
    assert reindex_resp.status_code == 200
    reindex_data = reindex_resp.json()["data"]
    assert "job_id" in reindex_data
    job_id = reindex_data["job_id"]

    # Check job status endpoint
    job_resp = client.get(f"/api/v1/indexing/jobs/{job_id}/", headers=headers)
    assert job_resp.status_code == 200
    job_data = job_resp.json()["data"]
    assert job_data["status"] == "completed"
    assert job_data["progress_percent"] == 100.0
    assert job_data["total_files"] >= 1

    # Check repository analytics alias
    analytics_resp = client.get(f"/api/v1/repositories/{repo_id}/analytics/", headers=headers)
    assert analytics_resp.status_code == 200
    assert "total_chunks" in analytics_resp.json()["data"]


def test_pr_review_ai_feature(client):
    reg_resp = client.post(
        "/api/v1/auth/register",
        json={"email": "pr_user@example.com", "password": "Password123!"},
    )
    token = reg_resp.json()["data"]["access"]
    headers = {"Authorization": f"Bearer {token}"}

    diff_sample = """diff --git a/app.py b/app.py
--- a/app.py
+++ b/app.py
@@ -1,3 +1,5 @@
+def divide(a, b):
+    return a / b
"""
    pr_resp = client.post(
        "/api/v1/ai/review-pr/",
        json={"title": "Add divide function", "diff": diff_sample},
        headers=headers,
    )
    assert pr_resp.status_code == 200
    data = pr_resp.json()["data"]
    assert "content" in data
    assert data["feature"] == "review_pr"
