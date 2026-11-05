"""AI code intelligence features: explain, generate docs, generate tests, detect bugs, PR review."""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from backend.app.dependencies import get_current_user
from backend.app.generation.llm_provider import get_llm_provider
from backend.app.generation.prompts import (
    BUGS_PROMPT,
    DOCS_PROMPT,
    EXPLAIN_PROMPT,
    PR_REVIEW_PROMPT,
    TESTS_PROMPT,
)
from backend.app.schemas import (
    DetectBugsRequest,
    ExplainCodeRequest,
    GenerateDocsRequest,
    GenerateTestsRequest,
    ReviewPRRequest,
)
from backend.core.database import get_db

router = APIRouter(prefix="/ai", tags=["AI Features"])


def _resolve_code(chunk_id: str | None, direct_code: str | None, user_id: str) -> tuple[str, str, str | None]:
    """Helper to resolve code and language from either chunk_id or direct request body."""
    if direct_code:
        return direct_code, "python", None

    if chunk_id:
        with get_db() as conn:
            row = conn.execute(
                """
                SELECT c.text, c.language, c.id
                FROM code_chunks c
                JOIN repositories r ON c.repository_id = r.id
                WHERE c.id = ? AND r.owner_id = ?
                """,
                (chunk_id, user_id),
            ).fetchone()
            if not row:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Code chunk not found or access denied.",
                )
            return row["text"], row["language"] or "python", row["id"]

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Either chunk_id or code must be provided.",
    )


def _execute_ai_feature(system_prompt: str, user_prompt: str, feature_name: str, user_id: str, chunk_id: str | None = None, metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    llm = get_llm_provider()
    start_time = time.time()

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    try:
        content = llm.generate(messages)
    except Exception:
        from backend.app.generation.llm_provider import MockProvider

        mock = MockProvider()
        content = mock.generate(messages)
    elapsed_ms = round((time.time() - start_time) * 1000)
    token_est = len(content.split()) * 2

    # Log interaction
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO query_logs (
                id, user_id, query_type, query_text, repository_id, results_count, tokens_used, latency_ms, created_at
            ) VALUES (hex(randomblob(16)), ?, ?, ?, NULL, 1, ?, ?, datetime('now'))
            """,
            (user_id, f"ai_{feature_name}", user_prompt[:100], token_est, elapsed_ms),
        )
        conn.commit()

    return {
        "status": "success",
        "data": {
            "content": content,
            "result": content,
            "feature": feature_name,
            "chunk_id": chunk_id,
            "metadata": metadata or {},
            "tokens_used": token_est,
            "model": getattr(llm, "model", "mock"),
        },
    }


@router.post("/explain/")
@router.post("/explain")
def explain_code(
    payload: ExplainCodeRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    code, lang, cid = _resolve_code(payload.chunk_id, payload.code, current_user["id"])
    user_prompt = f"Language: {lang}\nDetail level: {payload.detail_level}\n\n```{lang}\n{code}\n```"
    return _execute_ai_feature(
        system_prompt=EXPLAIN_PROMPT,
        user_prompt=user_prompt,
        feature_name="explain",
        user_id=current_user["id"],
        chunk_id=cid,
        metadata={"detail_level": payload.detail_level, "language": lang},
    )


@router.post("/generate-docs/")
@router.post("/generate-docs")
def generate_docs(
    payload: GenerateDocsRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    code, lang, cid = _resolve_code(payload.chunk_id, payload.code, current_user["id"])
    user_prompt = f"Language: {lang}\nFormat: {payload.format}\n\n```{lang}\n{code}\n```"
    return _execute_ai_feature(
        system_prompt=DOCS_PROMPT,
        user_prompt=user_prompt,
        feature_name="generate_docs",
        user_id=current_user["id"],
        chunk_id=cid,
        metadata={"format": payload.format, "language": lang},
    )


@router.post("/generate-tests/")
@router.post("/generate-tests")
def generate_tests(
    payload: GenerateTestsRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    code, lang, cid = _resolve_code(payload.chunk_id, payload.code, current_user["id"])
    framework = payload.framework
    if framework == "auto":
        framework = "pytest" if lang == "python" else "vitest"
    user_prompt = f"Language: {lang}\nTest framework: {framework}\n\n```{lang}\n{code}\n```"
    return _execute_ai_feature(
        system_prompt=TESTS_PROMPT,
        user_prompt=user_prompt,
        feature_name="generate_tests",
        user_id=current_user["id"],
        chunk_id=cid,
        metadata={"framework": framework, "language": lang},
    )


@router.post("/detect-bugs/")
@router.post("/detect-bugs")
def detect_bugs(
    payload: DetectBugsRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    code, lang, cid = _resolve_code(payload.chunk_id, payload.code, current_user["id"])
    user_prompt = f"Language: {lang}\n\n```{lang}\n{code}\n```"
    return _execute_ai_feature(
        system_prompt=BUGS_PROMPT,
        user_prompt=user_prompt,
        feature_name="detect_bugs",
        user_id=current_user["id"],
        chunk_id=cid,
        metadata={"language": lang},
    )


@router.post("/review-pr/")
@router.post("/review-pr")
def review_pr(
    payload: ReviewPRRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    user_prompt = f"PR Title: {payload.title}\n\nGit Diff:\n```diff\n{payload.diff}\n```"
    return _execute_ai_feature(
        system_prompt=PR_REVIEW_PROMPT,
        user_prompt=user_prompt,
        feature_name="review_pr",
        user_id=current_user["id"],
        metadata={"title": payload.title},
    )
