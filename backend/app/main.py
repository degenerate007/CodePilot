"""FastAPI application entrypoint for CodePilot AI."""

from __future__ import annotations

import sys
from contextlib import asynccontextmanager
from pathlib import Path

# Ensure both project root and backend directory are in sys.path
_backend_dir = Path(__file__).resolve().parent.parent
_root_dir = _backend_dir.parent
for _p in (str(_root_dir), str(_backend_dir)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

try:
    from fastapi.routing import _IncludedRouter
    if not hasattr(_IncludedRouter, "path"):
        _IncludedRouter.path = property(lambda self: getattr(getattr(self, "include_context", None), "prefix", ""))
except ImportError:
    pass

from backend.app.api import (
    ai_features,
    analytics,
    auth,
    chat,
    github,
    indexing,
    notifications,
    repositories,
    search,
)
from backend.app.schemas import HealthResponse
from backend.core.config import get_settings
from backend.core.database import init_db

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize SQLite database schema
    init_db()
    yield


app = FastAPI(
    title="CodePilot AI API",
    version="1.0.0",
    description="AI-powered code intelligence and RAG platform.",
    lifespan=lifespan,
)

# CORS Middleware
origins = settings.cors_origins
allow_origins = ["*"] if not origins or "*" in origins else origins

app.add_middleware(
    CORSMiddleware,
    allow_origins=allow_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", response_model=HealthResponse, tags=["Health"])
@app.get("/api/v1/health", response_model=HealthResponse, tags=["Health"])
@app.get("/api/v1/health/", response_model=HealthResponse, tags=["Health"])
def health() -> HealthResponse:
    return HealthResponse(
        status="healthy",
        service="codepilot-api",
        checks={"database": "ok", "app": "ok"},
    )


# Include API routers under /api/v1
app.include_router(auth.router, prefix="/api/v1")
app.include_router(repositories.router, prefix="/api/v1")
app.include_router(chat.router, prefix="/api/v1")
app.include_router(search.router, prefix="/api/v1")
app.include_router(ai_features.router, prefix="/api/v1")
app.include_router(analytics.router, prefix="/api/v1")
app.include_router(github.router, prefix="/api/v1")
app.include_router(indexing.router, prefix="/api/v1")
app.include_router(notifications.router, prefix="/api/v1")

# Also include directly at root for convenience
app.include_router(auth.router)
app.include_router(repositories.router)
app.include_router(chat.router)
app.include_router(search.router)
app.include_router(ai_features.router)
app.include_router(analytics.router)
app.include_router(github.router)
app.include_router(indexing.router)
app.include_router(notifications.router)
