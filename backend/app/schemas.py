"""Pydantic schemas for CodePilot FastAPI HTTP API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


# =============================================================================
# Common & Health
# =============================================================================
class HealthResponse(BaseModel):
    status: str = "healthy"
    service: str = "codepilot-api"
    checks: dict[str, str] = Field(default_factory=lambda: {"database": "ok"})


class ApiResponse(BaseModel):
    status: str = "success"
    data: Any = None
    message: str | None = None


class ErrorResponse(BaseModel):
    status: str = "error"
    message: str
    detail: str | None = None


# =============================================================================
# Auth Schemas
# =============================================================================
class UserRegisterRequest(BaseModel):
    email: str = Field(min_length=3)
    password: str = Field(min_length=8)
    first_name: str = Field(default="", max_length=100)
    last_name: str = Field(default="", max_length=100)
    username: str | None = None


class UserLoginRequest(BaseModel):
    email: str
    password: str


class RefreshTokenRequest(BaseModel):
    refresh: str


class ChangePasswordRequest(BaseModel):
    old_password: str
    new_password: str = Field(min_length=8)


class ProfileUpdateRequest(BaseModel):
    first_name: str | None = None
    last_name: str | None = None
    avatar_url: str | None = None


class UserResponse(BaseModel):
    id: str
    email: str
    first_name: str = ""
    last_name: str = ""
    username: str = ""
    github_username: str = ""
    avatar_url: str = ""
    is_verified: bool = False
    subscription_plan: str = "free"
    created_at: str | None = None


class AuthTokens(BaseModel):
    access: str
    refresh: str


class AuthResponseData(BaseModel):
    user: UserResponse
    access: str
    refresh: str


# =============================================================================
# Repository Schemas
# =============================================================================
class RepositoryCreateRequest(BaseModel):
    name: str
    description: str = ""
    source_type: str = "upload"  # "upload" | "github"
    github_url: str = ""
    default_branch: str = "main"


class RepositoryUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None


class RepositoryResponse(BaseModel):
    id: str
    name: str
    description: str = ""
    source_type: str = "upload"
    github_url: str = ""
    default_branch: str = "main"
    status: str = "pending"
    total_files: int = 0
    total_chunks: int = 0
    total_size_bytes: int = 0
    languages: dict[str, int] = Field(default_factory=dict)
    last_indexed_at: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class RepositoryFileResponse(BaseModel):
    id: str
    file_path: str
    file_name: str
    language: str = ""
    size_bytes: int = 0
    line_count: int = 0


# =============================================================================
# Chat & Conversation Schemas
# =============================================================================
class ConversationCreateRequest(BaseModel):
    repository_id: str | None = None
    title: str = "New Conversation"


class ConversationResponse(BaseModel):
    id: str
    title: str
    repository_id: str | None = None
    repository_name: str | None = None
    is_archived: bool = False
    message_count: int = 0
    last_message_at: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class MessageCreateRequest(BaseModel):
    content: str
    stream: bool = False


class MessageResponse(BaseModel):
    id: str
    role: str
    content: str
    sources: list[dict[str, Any]] = Field(default_factory=list)
    token_count: int = 0
    model_used: str | None = None
    created_at: str | None = None


# =============================================================================
# Search & Embeddings Schemas
# =============================================================================
class SearchRequest(BaseModel):
    query: str
    repository_ids: list[str] = Field(default_factory=list)
    repository_id: str | None = None
    filters: dict[str, Any] = Field(default_factory=dict)
    limit: int = 10


class SearchResultItem(BaseModel):
    chunk_id: str
    content: str
    file_path: str
    symbol_name: str | None = None
    chunk_type: str = "code"
    start_line: int = 0
    end_line: int = 0
    language: str = ""
    relevance_score: float = 0.0
    repository_id: str = ""


# =============================================================================
# AI Feature Schemas
# =============================================================================
class ExplainCodeRequest(BaseModel):
    chunk_id: str | None = None
    code: str | None = None
    language: str = "python"
    detail_level: str = "detailed"


class GenerateDocsRequest(BaseModel):
    chunk_id: str | None = None
    code: str | None = None
    language: str = "python"
    format: str = "markdown"


class GenerateTestsRequest(BaseModel):
    chunk_id: str | None = None
    code: str | None = None
    language: str = "python"
    framework: str = "auto"


class DetectBugsRequest(BaseModel):
    chunk_id: str | None = None
    code: str | None = None
    language: str = "python"


class ReviewPRRequest(BaseModel):
    diff: str
    title: str = ""


class AIResponse(BaseModel):
    content: str
    feature: str
    chunk_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
