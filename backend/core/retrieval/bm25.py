"""Identifier-aware tokenizer and BM25Okapi scoring for code retrieval."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Sequence

from backend.core.models import Chunk, ScoredChunk


def tokenize_code(text: str) -> list[str]:
    """Tokenize code preserving symbols, snake_case, and camelCase parts."""
    tokens: list[str] = []
    # Find all words/identifiers
    words = re.findall(r"[A-Za-z0-9_]+", text.lower())
    for word in words:
        tokens.append(word)
        # Split snake_case
        if "_" in word:
            parts = [p for p in word.split("_") if p]
            tokens.extend(parts)
        # Split camelCase
        camel_parts = re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?=[A-Z]|$)", word)
        if len(camel_parts) > 1:
            tokens.extend([p.lower() for p in camel_parts])
    return [t for t in tokens if len(t) > 1]


class BM25Index:
    """In-memory BM25Okapi index over code chunks."""

    def __init__(self, k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.corpus_size = 0
        self.avgdl = 0.0
        self.doc_lengths: list[int] = []
        self.doc_term_freqs: list[Counter] = []
        self.chunks: list[Chunk] = []
        self.idf: dict[str, float] = {}

    def index(self, chunks: Sequence[Chunk]) -> None:
        self.chunks = list(chunks)
        self.corpus_size = len(self.chunks)
        if self.corpus_size == 0:
            return

        total_length = 0
        df: Counter = Counter()

        self.doc_lengths = []
        self.doc_term_freqs = []

        for chunk in self.chunks:
            tokens = tokenize_code(chunk.text)
            length = len(tokens)
            self.doc_lengths.append(length)
            total_length += length

            tf = Counter(tokens)
            self.doc_term_freqs.append(tf)

            for term in tf:
                df[term] += 1

        self.avgdl = total_length / self.corpus_size

        # Compute IDF
        self.idf = {}
        for term, freq in df.items():
            # BM25 standard idf
            self.idf[term] = math.log((self.corpus_size - freq + 0.5) / (freq + 0.5) + 1.0)

    def search(self, query: str, k: int = 20) -> list[ScoredChunk]:
        if self.corpus_size == 0:
            return []

        query_tokens = tokenize_code(query)
        if not query_tokens:
            return []

        scores: list[float] = [0.0] * self.corpus_size

        for term in query_tokens:
            if term not in self.idf:
                continue
            idf_val = self.idf[term]
            for i, tf in enumerate(self.doc_term_freqs):
                freq = tf.get(term, 0)
                if freq == 0:
                    continue
                doc_len = self.doc_lengths[i]
                numerator = freq * (self.k1 + 1.0)
                denominator = freq + self.k1 * (1.0 - self.b + self.b * (doc_len / self.avgdl))
                scores[i] += idf_val * (numerator / denominator)

        # Pair scores with chunks
        results: list[ScoredChunk] = []
        for i, score in enumerate(scores):
            if score > 0.0:
                results.append(ScoredChunk(chunk=self.chunks[i], bm25_score=round(score, 4)))

        results.sort(key=lambda x: x.bm25_score or 0.0, reverse=True)
        return results[:k]
