# CodePilot AI — Pre-Migration Audit

## 1. Current Stack

| Layer | Technology | Notes |
|-------|-----------|-------|
| **Language** | Python 3.12 (backend), TypeScript (frontend) | pyproject.toml targets 3.11+, CI uses 3.12 |
| **Backend Framework** | Django 5.1.4 + DRF 3.15 | 11 Django apps under `backend/apps/` |
| **Auth** | SimpleJWT 5.4 | JWT tokens, email verification |
| **Task Queue** | Celery 5.4 + Redis 5.2 | Used for indexing tasks |
| **Database** | PostgreSQL 16 + pgvector (prod), SQLite (dev) | Embeddings stored as JSON in SQLite dev mode |
| **AI / Embeddings** | sentence-transformers 3.3 (`all-MiniLM-L6-v2`, 384d) | LangChain 0.3 in deps but barely used |
| **LLM Providers** | Groq, OpenAI, Ollama, Mock | OpenAI SDK for Groq via compatible endpoint |
| **Frontend** | React 18, Vite, Tailwind, ShadCN, React Query, Zustand | Full SPA at `frontend/` |
| **DevOps** | Docker, docker-compose (PG+Redis+API+Celery), GitHub Actions, Makefile | Vercel/Railway config referenced in docs |

## 2. Feature Inventory

### 2.1 Repository Management (`apps/repositories`)
- **Models**: `Repository` (name, url, status, metrics, languages JSON), `RepositoryFile` (path, language, hash, lines)
- **Views**: List (paginated, filtered), Detail (CRUD), Reindex (stub — TODO dispatch), Files (browsable, filtered), Upload (ZIP/TAR with extraction)
- **Tests**: `test_repositories.py` — CRUD, upload, pagination, permissions

### 2.2 Indexing Pipeline (`apps/indexing`)
- **RepositoryParser**: Walks repo dir, applies `FileFilter` (excluded dirs, extensions, size, binary detection), `detect_language` by extension
- **CodeChunker** (`chunker.py`):
  - Python: `ast.parse` → extract functions, classes, methods. Large classes split into header + method chunks. Extracts parameters, decorators, docstrings.
  - JS/TS: Regex-based function/class extraction (not AST — fragile)
  - Fallback: sliding-window (50-line window, 10-line overlap)
- **Constants**: Comprehensive exclusion lists (dirs, extensions, files), `MAX_FILE_SIZE=1MB`, `MAX_FILES_PER_REPO=50000`, `CHUNK_WINDOW_SIZE=50`
- **Celery Task** (`index_repository_task`): Full pipeline — parse → clear old data → chunk each file → bulk-create `CodeChunk` → update metrics. Also `process_uploaded_zip`.
- **Models**: `IndexingJob` (status, progress, timing), `IndexedFile` (path, hash, type)
- **Tests**: 20+ tests for language detection, file filtering, chunking (Python functions, classes, metadata, sliding window, empty files, JS), parser (repos, exclusions, binary, hashes), and full pipeline integration

### 2.3 Embeddings & Search (`apps/embeddings`)
- **EmbeddingGenerator**: Lazy-loads `all-MiniLM-L6-v2`, single + batch generation, text augmentation (prepends file/language/symbol), cosine similarity
- **SemanticSearchService**: Generates query embedding → loads all chunks from DB → computes cosine similarity in Python → filters by min_score → returns `SearchResult` objects
- **CodeChunk model**: content, lines, chunk_type, metadata JSON, embedding JSON, embedding_model
- **Tests**: Embedding generation, normalization, similarity (high for similar, low for different), text augmentation, search (relevance, scoping, limits, thresholds), API endpoints

### 2.4 Chat & RAG (`apps/chat`)
- **Models**: `Conversation` (user, repo, title, archived), `Message` (role, content, context_chunks JSON, token_count, model_used)
- **RAGPipeline**: search_for_rag → format context → PromptBuilder.build_messages → LLM generate/stream → return `RAGResponse`
- **PromptBuilder**: System prompt (answer from context only, don't fabricate), context formatting with source labels, history trimming (last 6 messages, 1000 char cap)
- **Streaming**: Django `StreamingHttpResponse` with SSE, accumulates content and saves to DB on completion
- **Tests**: PromptBuilder (basic, context, history, repo name, trimming), MockProvider, RAGPipeline, ConversationAPI CRUD, message sending, history

### 2.5 AI Features (`apps/ai`)
- **LLM Provider interface**: Abstract `LLMProvider` with `generate()` and `generate_stream()`. Implementations: `GroqProvider`, `OpenAIProvider`, `OllamaProvider`, `MockProvider`
- **Factory**: `get_llm_provider(name)` and `get_default_provider()` with key validation
- **Prompts**: `EXPLAIN_PROMPT`, `GENERATE_DOCS_PROMPT`, `GENERATE_TESTS_PROMPT`, `DETECT_BUGS_PROMPT`, `PR_REVIEW_PROMPT`
- **AIFeatureService**: explain_code, generate_docs, generate_tests (with auto framework detection), detect_bugs. Each takes a chunk_id, fetches from DB, builds messages, calls LLM
- **Tests**: Service-level (mock LLM) + API endpoint tests (auth, not-found, permissions)

### 2.6 Analytics (`apps/analytics`)
- **AnalyticsService**: user dashboard stats, per-repo analytics (language breakdown, embedding coverage, conversations), usage stats (daily queries/tokens)
- **ActivityTracker**: logs user actions, increments daily stats
- **Models**: `DailyUsageStats`, `UserActivity`

### 2.7 Other Apps
- **accounts**: Custom User model, JWT auth views, email verification (token-based)
- **github**: OAuth flow, GitHub API client (list repos, clone), GitHubToken model
- **notifications**: Notification model, mark-read, WebSocket stubs
- **common**: BaseModel (UUID pk, timestamps), pagination classes, encryption utils, exceptions
- **core**: Enums (RepositoryStatus, IndexingStatus, FileType, ChatMessageRole, SubscriptionPlan, NotificationType)

## 3. Folder Layout

```
CodePilot/
├── backend/
│   ├── apps/
│   │   ├── accounts/     (models, views, serializers, tokens, tests — 14 files)
│   │   ├── ai/           (services/{llm_provider, prompts, prompt_builder, rag_pipeline, features}, views, tests — 15 files)
│   │   ├── analytics/    (models, services, views, tests — 11 files)
│   │   ├── chat/         (models, views, serializers, tests — 10 files)
│   │   ├── common/       (models, pagination, permissions, utils, exceptions, views — 8 files)
│   │   ├── core/         (enums — 3 files)
│   │   ├── embeddings/   (models, services/{generator, search}, tasks, views, tests — 12 files)
│   │   ├── github/       (models, services/{api_client, oauth}, views, tests — 11 files)
│   │   ├── indexing/     (models, services/{chunker, constants, file_filter, language_detector, parser}, tasks, views, tests — 16 files)
│   │   ├── notifications/ (models, views, tests — 9 files)
│   │   └── repositories/ (models, views, serializers, permissions, tests — 12 files)
│   ├── config/           (settings/{base,dev,prod}, urls, celery, wsgi, asgi)
│   ├── requirements/     (base.txt, ci.txt, development.txt, production.txt)
│   ├── Dockerfile, manage.py, pyproject.toml, pytest.ini, .env.example
├── frontend/             (React SPA: src/, tests/, package.json, vite/tailwind/ts configs)
├── docs/                 (15 design documents: 00-14)
├── docker-compose.yml    (db, redis, api, celery — 4 services)
├── Makefile, README.md, .github/workflows/ci.yml
```

## 4. Test Coverage

| Area | Test File | Test Count | Type |
|------|-----------|------------|------|
| Language detector | `test_services.py` | 6 | Unit |
| File filter | `test_services.py` | 9 | Unit |
| Chunker | `test_services.py` | 8 | Unit |
| Repository parser | `test_services.py` | 7 | Unit |
| Indexing pipeline | `test_pipeline.py` | 9 | Integration (DB) |
| Embedding generator | `test_embeddings.py` | 7 | Unit |
| Semantic search | `test_embeddings.py` | 4 | Integration (DB) |
| Search API | `test_embeddings.py` | 5 | API |
| AI features service | `test_ai_features.py` | 5 | Integration (DB) |
| AI feature APIs | `test_ai_features.py` | 8 | API |
| Prompt builder | `test_chat.py` | 5 | Unit |
| Mock provider | `test_chat.py` | 2 | Unit |
| RAG pipeline | `test_chat.py` | 2 | Integration |
| Conversation API | `test_chat.py` | 8 | API |
| Send message | `test_chat.py` | 5 | API |
| Repository CRUD | `test_repositories.py` | ~15 | API |
| Analytics | `test_analytics.py` | ~8 | Mixed |
| Auth | `test_auth.py` | ~12 | API |
| GitHub | `test_github.py` | ~6 | Mixed |
| **Total** | | **~157** | |

All tests require Django DB fixtures (even pure unit tests for chunker/filter are not isolated from Django settings imports).

## 5. Known Weaknesses

### Critical (must fix in migration)
1. **JS/TS chunking is regex-based**, not AST. Misses arrow functions in many forms, class methods, and nested structures. Must replace with tree-sitter.
2. **Search loads ALL embeddings into memory** and computes cosine similarity in a Python loop — O(n) per query. No vector index at all (pgvector is in deps but unused). Replace with ChromaDB.
3. **No BM25 or hybrid retrieval** — pure dense search only. Keyword matches (exact function names) can be missed.
4. **No reranking** — raw cosine similarity scores determine the final ranking.
5. **No commit history indexing** — PyDriller is not in deps, git log is not used.
6. **No query routing** — all queries treated identically regardless of type.
7. **No citation verification** — LLM answers are not checked against retrieved context.
8. **No incremental indexing** — reindex clears ALL data and reprocesses everything.

### Moderate
9. **Embedding model is `all-MiniLM-L6-v2`** (general-purpose, 384d). Code-specific models (BGE, Jina code) would perform better.
10. **No markdown/doc chunking** — README/docs are chunked by sliding window, losing heading context.
11. **Token budget is char-based** (2000-char truncation), not actual token counting.
12. **LangChain is in deps** but only `openai` SDK is actually used. Dead dependency.
13. **Context header only in `augment_text`** for embedding, not in the chunk text itself.
14. **No evaluation harness** — no benchmarks, no metrics, no ablation framework.

### Minor / Debt
15. All tests depend on Django — even pure-logic tests import from Django apps. Must decouple.
16. `RepositoryReindexView` has a TODO stub — Celery task is never dispatched.
17. `PR_REVIEW_PROMPT` exists but has no endpoint or service.
18. Analytics models (`DailyUsageStats`, `UserActivity`) are barely integrated.
19. Notification and GitHub OAuth are scaffolded but minimal.
20. Frontend is a full React SPA — to be replaced entirely with Streamlit.

## 6. Gap Analysis

| Feature | Already Exists | Exists but Must Be Migrated | Missing (To Be Built) |
|---------|---------------|---------------------------|----------------------|
| **Repo registration by URL** | GitHub OAuth clone (partial) | Port to GitPython clone, remove OAuth | Shallow clone, incremental pull |
| **ZIP upload** | ✅ Full (Django view) | Port to FastAPI endpoint | — |
| **File tree walk + filtering** | ✅ `FileFilter`, `RepositoryParser` | Port (remove Django imports) | Binary detection improvements |
| **Language detection** | ✅ Extension-based | Port as-is | — |
| **Python AST chunking** | ✅ `ast.parse` based | Rewrite with tree-sitter | Context headers, import tracking, oversized splitting, tiny merging |
| **JS/TS chunking** | ❌ Regex only | — | tree-sitter JS/TS grammars |
| **Class summary chunks** | Partial (header only) | — | Signature + docstring + method list |
| **Commit chunking** | ❌ | — | PyDriller extraction, diff trimming, symbol extraction |
| **Doc/Markdown chunking** | ❌ | — | Heading-aware splitter, heading path context |
| **Naive baselines** | Sliding window exists | — | Fixed 500-char, fixed 500-char+100 overlap |
| **Chunk schema** | `CodeChunkResult` dataclass | Unify to spec `Chunk` dataclass | `chunk_id`, `content_hash`, `commit_hash`, `date`, `extra` |
| **Embedding generation** | ✅ sentence-transformers | Port, add swappable interface | BGE, Jina, Nomic, hosted API options |
| **Text augmentation** | ✅ `augment_text` | Port into context header | — |
| **Vector store** | SQLite JSON + in-memory cosine | Replace entirely | ChromaDB with metadata filters, Qdrant interface |
| **BM25 search** | ❌ | — | rank_bm25 + identifier-aware tokenizer |
| **Hybrid retrieval (RRF)** | ❌ | — | Dense + BM25 fusion |
| **Cross-encoder reranker** | ❌ | — | `bge-reranker-base` |
| **Query router** | ❌ | — | LLM-based classification (code/history/docs/mixed) |
| **Prompt building** | ✅ `PromptBuilder` | Port, add citation format | Token-budget trimming, citation tags |
| **Citation verification** | ❌ | — | Post-process answer, validate sources |
| **System prompt** | ✅ Good quality | Port, enhance | Add "cite every claim" rule |
| **LLM provider interface** | ✅ Full (Groq, OpenAI, Ollama, Mock) | Port (remove `django.conf.settings`) | — |
| **Streaming responses** | ✅ Django SSE | Port to FastAPI StreamingResponse | — |
| **RAG pipeline** | ✅ `RAGPipeline` | Port with new retrieval layer | — |
| **Explain code** | ✅ `AIFeatureService.explain_code` | Port (remove Django ORM) | — |
| **Generate docs** | ✅ | Port | — |
| **Generate tests** | ✅ (with auto-framework) | Port | — |
| **Detect bugs** | ✅ | Port | — |
| **Conversation history** | ✅ Django models | Port to SQLite/Pydantic | — |
| **FastAPI backend** | ❌ | — | All endpoints from spec |
| **Streamlit frontend** | ❌ | — | Full UI (chat, search, repo, debug, eval) |
| **Evaluation harness** | ❌ | — | Benchmark JSON, metrics, ablation, plots |
| **Incremental indexing** | ❌ | — | Track last commit, re-index changed files only |
| **Repo stats endpoint** | ✅ `AnalyticsService` | Simplify and port | — |
| **Docker setup** | ✅ (PG+Redis+API+Celery) | Simplify (backend+frontend only) | — |
| **CI workflow** | ✅ (lint+test+frontend build) | Update for new stack | Streamlit import check |
| **Tests** | ✅ 157 tests | Port non-Django tests, rewrite API tests | New module tests |
| **Stretch: HyDE, query rewrite** | ❌ | — | After core is stable |
