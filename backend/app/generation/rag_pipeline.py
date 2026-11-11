"""RAG pipeline orchestrating retrieval, query routing, reranking, and generation with citation verification."""

from __future__ import annotations

import logging
from collections.abc import Generator
from dataclasses import dataclass, field
from typing import Any

from backend.app.generation.citation import verify_answer_citations
from backend.app.generation.llm_provider import MockProvider, get_llm_provider
from backend.app.generation.prompt_builder import PromptBuilder
from backend.app.router import QueryRouter, QueryType
from backend.core.interfaces import LLMProvider
from backend.core.models import ScoredChunk
from backend.core.retrieval.bm25 import BM25Index
from backend.core.retrieval.embedder import SentenceTransformersEmbedder
from backend.core.retrieval.hybrid import CrossEncoderReranker, reciprocal_rank_fusion
from backend.core.retrieval.vector_store import SQLiteVectorStore

logger = logging.getLogger(__name__)


@dataclass
class RAGResponse:
    content: str
    sources: list[dict[str, Any]] = field(default_factory=list)
    token_count: int = 0
    model_used: str = ""
    query_type: str = "code"
    citation_verification: dict[str, Any] = field(default_factory=dict)


class RAGPipeline:
    """Full RAG Pipeline with Query Routing, Hybrid Retrieval, Cross-Encoder Reranking, and Citation Verification."""

    def __init__(self, llm_provider: LLMProvider | None = None):
        self.llm = llm_provider or get_llm_provider()
        self.vector_store = SQLiteVectorStore()
        self.embedder = SentenceTransformersEmbedder()
        self.reranker = CrossEncoderReranker()
        self.router = QueryRouter(llm_provider=self.llm)
        self.prompt_builder = PromptBuilder()

    def retrieve(
        self,
        query: str,
        repository_id: str | None = None,
        top_k: int = 5,
        query_type: QueryType | None = None,
    ) -> list[ScoredChunk]:
        """Perform hybrid retrieval with BM25, dense search, RRF fusion, and cross-encoder reranking."""
        query_embedding = self.embedder.embed_query(query)
        filters: dict[str, Any] = {}
        if repository_id:
            filters["repository_id"] = repository_id

        if query_type == QueryType.DOCS:
            filters["chunk_type"] = "doc"
        elif query_type == QueryType.HISTORY:
            filters["chunk_type"] = "commit"

        # Dense retrieval
        dense_results = self.vector_store.query(
            embedding=query_embedding,
            k=max(top_k * 3, 15),
            filters=filters if filters else None,
        )

        # If filtered search returned nothing, retry without chunk_type restriction
        if not dense_results and "chunk_type" in filters:
            relaxed_filters = {"repository_id": repository_id} if repository_id else None
            dense_results = self.vector_store.query(
                embedding=query_embedding,
                k=max(top_k * 3, 15),
                filters=relaxed_filters,
            )

        if not dense_results:
            return []

        # In-memory BM25 over candidate chunks
        chunks = [r.chunk for r in dense_results]
        bm25_index = BM25Index()
        bm25_index.index(chunks)
        bm25_results = bm25_index.search(query, k=len(chunks))

        # Reciprocal Rank Fusion
        fused = reciprocal_rank_fusion(
            dense_results=dense_results,
            bm25_results=bm25_results,
            k=60,
            top_n=max(top_k * 2, 10),
        )
        candidates = fused if fused else dense_results[: max(top_k * 2, 10)]

        # Cross-Encoder Reranking
        if candidates and hasattr(self, "reranker"):
            try:
                candidate_texts = [c.chunk.text for c in candidates]
                rerank_scores = self.reranker.score(query, candidate_texts)
                for sc, r_score in zip(candidates, rerank_scores, strict=False):
                    sc.rerank_score = r_score
                candidates.sort(key=lambda x: x.rerank_score if x.rerank_score is not None else -1.0, reverse=True)
            except Exception as exc:
                logger.debug("Reranker failed (%s), using RRF ranking", exc)

        return candidates[:top_k]

    def generate_response(
        self,
        query: str,
        repository_id: str | None = None,
        conversation_history: list[dict[str, str]] | None = None,
        repository_name: str = "",
    ) -> RAGResponse:
        # Route query
        q_type = self.router.classify(query)

        # Retrieve relevant chunks
        scored_chunks = self.retrieve(query, repository_id=repository_id, top_k=5, query_type=q_type)
        chunks = [sc.chunk for sc in scored_chunks]

        messages = self.prompt_builder.build_messages(
            query=query,
            context_chunks=chunks,
            conversation_history=conversation_history,
            repository_name=repository_name,
        )

        try:
            content = self.llm.generate(messages)
        except Exception as e:
            fallback = MockProvider().generate(messages)
            content = f"[CodePilot Notice: Provider encountered an issue ({e}). Offline fallback response]:\n\n{fallback}"

        # Verify citations
        citation_res = verify_answer_citations(content, chunks)

        sources = [
            {
                "file_path": c.file_path,
                "symbol_name": c.symbol_name,
                "start_line": c.start_line,
                "end_line": c.end_line,
                "language": c.language,
                "chunk_id": c.chunk_id,
            }
            for c in chunks
        ]

        token_est = len(content.split()) * 2

        return RAGResponse(
            content=content,
            sources=sources,
            token_count=token_est,
            model_used=getattr(self.llm, "model", "mock"),
            query_type=q_type.value,
            citation_verification=citation_res.to_dict(),
        )

    def generate_response_stream(
        self,
        query: str,
        repository_id: str | None = None,
        conversation_history: list[dict[str, str]] | None = None,
        repository_name: str = "",
    ) -> Generator[dict[str, Any], None, None]:
        q_type = self.router.classify(query)

        scored_chunks = self.retrieve(query, repository_id=repository_id, top_k=5, query_type=q_type)
        chunks = [sc.chunk for sc in scored_chunks]

        sources = [
            {
                "file_path": c.file_path,
                "symbol_name": c.symbol_name,
                "start_line": c.start_line,
                "end_line": c.end_line,
                "language": c.language,
                "chunk_id": c.chunk_id,
            }
            for c in chunks
        ]

        yield {"type": "sources", "sources": sources, "query_type": q_type.value}

        messages = self.prompt_builder.build_messages(
            query=query,
            context_chunks=chunks,
            conversation_history=conversation_history,
            repository_name=repository_name,
        )

        full_content = ""
        try:
            for token in self.llm.generate_stream(messages):
                full_content += token
                yield {"type": "chunk", "content": token}
        except Exception as e:
            err_msg = f"\n\n[CodePilot Notice: Provider encountered an issue ({e}). Offline fallback response]:\n\n"
            full_content += err_msg
            yield {"type": "chunk", "content": err_msg}
            for token in MockProvider().generate_stream(messages):
                full_content += token
                yield {"type": "chunk", "content": token}

        # Citation verification
        citation_res = verify_answer_citations(full_content, chunks)
        token_est = len(full_content.split()) * 2

        yield {
            "type": "done",
            "content": full_content,
            "token_count": token_est,
            "model_used": getattr(self.llm, "model", "mock"),
            "query_type": q_type.value,
            "citation_verification": citation_res.to_dict(),
        }
