"""Run core metric demonstrations and print exact values.
We add the project root to sys.path so imports like `backend.app.main` work.
"""

import sys, os

# Ensure the repository root (the directory containing 'backend') is on sys.path
repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ""))
if repo_root not in sys.path:
    sys.path.insert(0, repo_root)

from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.generation.citation import CitationVerifier
from backend.core.models import Chunk
from backend.core.retrieval.bm25 import BM25Index
from backend.core.retrieval.hybrid import CrossEncoderReranker
from backend.core.database import init_db


def citation_demo():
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
    answer = (
        "As seen in `src/auth/service.py` (lines 10-20), authentication is handled here.\n"
        "Also check `connection.py` for database setup.\n"
        "However, `nonexistent/fake_file.py` does not exist in context."
    )
    verifier = CitationVerifier()
    res = verifier.verify(answer, chunks)
    print("Citation Verification:")
    print(f"verified_count = {res.verified_count}")
    print(f"unverified_count = {res.unverified_count}")
    print(f"precision = {res.precision:.4f}\n")


def bm25_demo():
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
    bm25 = BM25Index()
    bm25.index(chunks)
    results = bm25.search("authenticate", k=5)
    print("BM25 Search (query='authenticate'):")
    for i, r in enumerate(results, 1):
        print(f"{i}. chunk_id={r.chunk.chunk_id} bm25_score={r.bm25_score}")
    print()


def reranker_demo():
    reranker = CrossEncoderReranker()
    query = "database connection pool"
    texts = [
        "This file configures the PostgreSQL database connection pool and pool size.",
        "Unrelated CSS styles for dark mode button components.",
        "User authentication and JWT token verification handler.",
    ]
    scores = reranker.score(query, texts)
    print("Cross-Encoder Reranker Scores:")
    for idx, sc in enumerate(scores, 1):
        print(f"{idx}. score={sc:.4f}")
    print()


def indexing_job_demo():
    client = TestClient(app)
    # Register a user
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "metrics_user@example.com", "password": "Password123!"},
    )
    token = reg.json()["data"]["access"]
    headers = {"Authorization": f"Bearer {token}"}
    # Create zip with two files
    import io, zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("app.py", "def run():\n    return 'OK'\n")
        zf.writestr("docs.md", "# Guide\nThis is a user guide.\n")
    buf.seek(0)
    upload = client.post(
        "/api/v1/repositories/upload/",
        data={"name": "metrics-repo"},
        files={"file": ("repo.zip", buf, "application/zip")},
        headers=headers,
    )
    repo_id = upload.json()["data"]["id"]
    reindex = client.post(
        f"/api/v1/repositories/{repo_id}/reindex/?incremental=true",
        headers=headers,
    )
    job_id = reindex.json()["data"]["job_id"]
    job = client.get(f"/api/v1/indexing/jobs/{job_id}/", headers=headers).json()["data"]
    print("Indexing Job Metrics:")
    print(f"status = {job['status']}")
    print(f"progress_percent = {job['progress_percent']}")
    print(f"total_files = {job['total_files']}")
    analytics = client.get(f"/api/v1/repositories/{repo_id}/analytics/", headers=headers).json()["data"]
    print("Repository Analytics:")
    print(f"total_chunks = {analytics.get('total_chunks', 'N/A')}")
    print()


def main():
    init_db()
    citation_demo()
    bm25_demo()
    reranker_demo()
    indexing_job_demo()

if __name__ == "__main__":
    main()
