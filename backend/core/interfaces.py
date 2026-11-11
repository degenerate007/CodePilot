"""Abstract interfaces for swappable pipeline components."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator, Sequence
from typing import Any

from backend.core.models import Chunk, ScoredChunk


class Embedder(ABC):
    """Turns text into dense vectors. Implementations may call local or hosted models."""

    @property
    @abstractmethod
    def model_name(self) -> str:
        raise NotImplementedError

    @property
    @abstractmethod
    def dimensions(self) -> int:
        raise NotImplementedError

    @abstractmethod
    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed documents in batch."""
        raise NotImplementedError

    @abstractmethod
    def embed_query(self, text: str) -> list[float]:
        """Embed a search query (some models use a different prefix)."""
        raise NotImplementedError


class VectorStore(ABC):
    """Persistent vector index with metadata filters.

    A Qdrant implementation can replace Chroma without changing callers.
    """

    @abstractmethod
    def upsert(self, chunks: Sequence[Chunk], embeddings: Sequence[Sequence[float]]) -> None:
        raise NotImplementedError

    @abstractmethod
    def delete(self, chunk_ids: Sequence[str]) -> None:
        raise NotImplementedError

    @abstractmethod
    def query(
        self,
        embedding: Sequence[float],
        k: int,
        filters: dict[str, Any] | None = None,
    ) -> list[ScoredChunk]:
        raise NotImplementedError

    @abstractmethod
    def get(self, chunk_id: str) -> Chunk | None:
        raise NotImplementedError

    @abstractmethod
    def existing_content_hashes(self, repo_id: str | None = None) -> dict[str, str]:
        """Map chunk_id -> content_hash for incremental indexing."""
        raise NotImplementedError


class LLMProvider(ABC):
    """Chat completion backend. Keep env names LLM_PROVIDER / GROQ_API_KEY / OPENAI_API_KEY."""

    @abstractmethod
    def generate(self, messages: list[dict], **kwargs: Any) -> str:
        raise NotImplementedError

    @abstractmethod
    def generate_stream(self, messages: list[dict], **kwargs: Any) -> Iterator[str]:
        raise NotImplementedError


class Reranker(ABC):
    """Cross-encoder that scores (query, chunk) pairs."""

    @abstractmethod
    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        raise NotImplementedError
