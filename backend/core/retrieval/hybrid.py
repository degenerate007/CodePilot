"""Hybrid retrieval (RRF) and Cross-Encoder reranker."""

from __future__ import annotations

from collections.abc import Sequence

from backend.core.interfaces import Reranker
from backend.core.models import Chunk, ScoredChunk


def reciprocal_rank_fusion(
    dense_results: Sequence[ScoredChunk],
    bm25_results: Sequence[ScoredChunk],
    k: int = 60,
    top_n: int = 10,
) -> list[ScoredChunk]:
    """Combines dense vector search and BM25 search using Reciprocal Rank Fusion (RRF)."""
    scores: dict[str, float] = {}
    chunk_map: dict[str, Chunk] = {}
    dense_scores: dict[str, float] = {}
    bm25_scores: dict[str, float] = {}

    # Dense ranks
    for rank, item in enumerate(dense_results, 1):
        cid = item.chunk.chunk_id
        chunk_map[cid] = item.chunk
        if item.dense_score is not None:
            dense_scores[cid] = item.dense_score
        scores[cid] = scores.get(cid, 0.0) + (1.0 / (k + rank))

    # BM25 ranks
    for rank, item in enumerate(bm25_results, 1):
        cid = item.chunk.chunk_id
        chunk_map[cid] = item.chunk
        if item.bm25_score is not None:
            bm25_scores[cid] = item.bm25_score
        scores[cid] = scores.get(cid, 0.0) + (1.0 / (k + rank))

    fused: list[ScoredChunk] = []
    for cid, rrf_score in sorted(scores.items(), key=lambda x: x[1], reverse=True)[:top_n]:
        fused.append(
            ScoredChunk(
                chunk=chunk_map[cid],
                dense_score=dense_scores.get(cid),
                bm25_score=bm25_scores.get(cid),
                fused_score=round(rrf_score, 5),
            )
        )

    return fused


class CrossEncoderReranker(Reranker):
    """Reranks candidates using a cross-encoder or heuristic query-term overlap."""

    def __init__(self, model_name: str | None = None):
        self.model_name = model_name or "BAAI/bge-reranker-base"
        self._model = None

    def _get_model(self):
        if self._model is None:
            from backend.core.config import get_settings

            provider = get_settings().embedding_provider.lower()
            if provider in ("local", "mock", "fallback", "fast"):
                self._model = "HEURISTIC"
                return self._model

            try:
                from sentence_transformers import CrossEncoder

                self._model = CrossEncoder(self.model_name)
            except Exception:
                self._model = "HEURISTIC"
        return self._model

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        if not texts:
            return []

        model = self._get_model()
        if model != "HEURISTIC":
            pairs = [[query, text] for text in texts]
            scores = model.predict(pairs)
            return [float(s) for s in scores]

        # Heuristic score: query token occurrence & exact matching
        query_words = set(query.lower().split())
        scores = []
        for text in texts:
            text_lower = text.lower()
            matches = sum(1 for w in query_words if w in text_lower)
            scores.append(round(matches / max(1, len(query_words)), 4))
        return scores
