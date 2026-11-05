"""Dense vector embedding generator."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Sequence

from backend.core.config import get_settings
from backend.core.interfaces import Embedder

logger = logging.getLogger(__name__)

_model_cache = None


class SentenceTransformersEmbedder(Embedder):
    """Sentence Transformers dense vector embedder with instant offline fallback."""

    def __init__(self, model_name: str | None = None):
        settings = get_settings()
        self._model_name = model_name or settings.embedding_model
        self._provider = settings.embedding_provider.lower()
        self._dimensions = 384

    def _get_model(self):
        global _model_cache
        if _model_cache is None:
            # If set to local or offline, avoid blocking network calls completely
            if self._provider in ("local", "mock", "fallback", "fast"):
                _model_cache = "FALLBACK"
                return _model_cache

            try:
                import os
                os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
                from sentence_transformers import SentenceTransformer

                _model_cache = SentenceTransformer(self._model_name)
            except Exception as e:
                logger.warning(f"Could not load SentenceTransformer ({e}). Using deterministic fallback.")
                _model_cache = "FALLBACK"
        return _model_cache

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []

        model = self._get_model()
        if model != "FALLBACK":
            try:
                embeddings = model.encode(list(texts), normalize_embeddings=True, show_progress_bar=False)
                return embeddings.tolist()
            except Exception:
                pass

        # Fast deterministic normalized 384d embedding
        return [self._fallback_embedding(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self.embed([text])[0]

    def _fallback_embedding(self, text: str) -> list[float]:
        """Deterministic 384-dim normalized vector from text hash in < 0.1ms."""
        vec = []
        for i in range(self._dimensions):
            h = int(hashlib.sha256(f"{text}:{i}".encode()).hexdigest(), 16)
            vec.append((h % 1000) / 1000.0 - 0.5)

        norm = sum(x * x for x in vec) ** 0.5 or 1.0
        return [x / norm for x in vec]
