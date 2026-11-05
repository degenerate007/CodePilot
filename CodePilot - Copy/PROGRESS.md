# Migration Progress

## How to resume
Read AUDIT.md, then this file, then run: `git status`, and the test commands below.

## Commands
- Run test suite: `python -m pytest` (from repo root; uses root pyproject.toml, `backend/tests`)
- Run backend: `uvicorn backend.app.main:app --reload --host 0.0.0.0 --port 8000`
- Lint backend: `python -m ruff check backend/app backend/core backend/tests`

## Phase status
| Phase | Name | Status | Notes |
|---|---|---|---|
| 1 | Foundation and contracts | DONE | Skeleton, contracts, config, interfaces, smoke tests |
| 2 | Ingestion | DONE | File filtering, language detection, archive extraction (ZIP/TAR), RawFile models |
| 3 | Chunking | DONE | AST-based Python chunking (functions, classes, methods), sliding window fallback |
| 4 | Indexing and retrieval | DONE | SQLite vector store with cosine similarity, BM25 indexing, RRF hybrid retrieval |
| 5 | Generation and router | DONE | Groq, OpenAI, Ollama, Mock providers, prompt builder, RAG pipeline with SSE stream |
| 6 | FastAPI backend | DONE | Full FastAPI REST API covering Auth, Repositories, Upload, Search, Chat, AI, Analytics, GitHub, Notifications |
| 7 | Frontend integration | READY | React SPA configured with /api/v1 compatible routes |

## Completed FastAPI Endpoints
- **Health**: `GET /health`, `GET /api/v1/health`
- **Auth**: `POST /api/v1/auth/register`, `POST /api/v1/auth/login`, `POST /api/v1/auth/refresh`, `POST /api/v1/auth/logout`, `GET /api/v1/users/me`, `PATCH /api/v1/users/me`, `POST /api/v1/auth/password/change` (and `/accounts/auth/*` aliases)
- **Repositories**: `GET /api/v1/repositories/`, `POST /api/v1/repositories/`, `GET /api/v1/repositories/{id}/`, `PATCH /api/v1/repositories/{id}/`, `DELETE /api/v1/repositories/{id}/`, `POST /api/v1/repositories/{id}/reindex/`, `GET /api/v1/repositories/{id}/files/`, `POST /api/v1/repositories/upload/`
- **Chat**: `GET /api/v1/chat/conversations/`, `POST /api/v1/chat/conversations/`, `GET /api/v1/chat/conversations/{id}/`, `DELETE /api/v1/chat/conversations/{id}/`, `POST /api/v1/chat/conversations/{id}/messages/`, `GET /api/v1/chat/conversations/{id}/messages/list/`, `POST /api/v1/chat/conversations/{id}/messages/stream/` (SSE)
- **Search**: `POST /api/v1/embeddings/search/`, `POST /api/v1/search`
- **AI Features**: `POST /api/v1/ai/explain/`, `POST /api/v1/ai/generate-docs/`, `POST /api/v1/ai/generate-tests/`, `POST /api/v1/ai/detect-bugs/`, `POST /api/v1/ai/review-pr/`
- **Analytics**: `GET /api/v1/analytics/dashboard/`, `GET /api/v1/analytics/repositories/{id}/`, `GET /api/v1/analytics/usage/`, `GET /api/v1/analytics/activity/`
- **GitHub**: `GET /api/v1/github/oauth/`, `POST /api/v1/github/callback/`, `POST /api/v1/github/disconnect/`, `GET /api/v1/github/repos/`, `POST /api/v1/github/import/`, `POST /api/v1/github/webhook/`
- **Notifications**: `GET /api/v1/notifications/`, `POST /api/v1/notifications/{id}/read/`
- **Indexing Jobs**: `GET /api/v1/indexing/jobs/{id}/`, `GET /api/v1/indexing/jobs/`
- **Repository Analytics Alias**: `GET /api/v1/repositories/{id}/analytics/`

## Advanced Features Implemented
- **Query Router**: LLM classifier with fast heuristic regex fallback (`QueryType.CODE`, `QueryType.HISTORY`, `QueryType.DOCS`, `QueryType.MIXED`).
- **Citation Verification**: Post-processing validation of generated responses against retrieved context chunks, identifying verified vs unverified/hallucinated citations with precision score.
- **Cross-Encoder Reranker**: Integrated `CrossEncoderReranker` into `RAGPipeline.retrieve` and `/api/v1/search` for post-RRF reranking.
- **Multi-Language & Markdown Chunking**: Added JS/TS function, arrow function, class, and method chunking, plus heading-aware Markdown documentation chunking preserving breadcrumb paths (`chunk_type="doc"`).
- **Git Commit Ingestion**: Commit extraction via GitPython and commit chunking (`chunk_type="commit"`).
- **Incremental Indexing**: Hash-based skip of unchanged files on reindex, updating only modified/added files.
- **Indexing Job Tracking**: `indexing_jobs` table and `/api/v1/indexing/jobs/{id}` endpoint tracking progress percent, total files, and status.
- **Resilient AI Providers**: Groq model migration (`openai/gpt-oss-20b`) with automatic model fallback and graceful offline mock fallback.

## Handoff log
- 2026-10-31: FastAPI backend migration initial pass.
- 2026-11-01: Fixed remaining backend functionality (Query Router, Citation Verification, JS/TS/MD chunking, Reranking, Git commits, Incremental indexing, Indexing jobs API). All 21 tests passing, ruff linting clean.
