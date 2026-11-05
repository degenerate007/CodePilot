"""Citation extraction and verification against retrieved code context."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from backend.core.models import Chunk


@dataclass
class Citation:
    raw_reference: str
    file_path: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    symbol_name: str | None = None
    is_verified: bool = False
    matched_chunk_id: str | None = None


@dataclass
class CitationVerificationResult:
    citations: list[Citation] = field(default_factory=list)
    verified_count: int = 0
    unverified_count: int = 0
    precision: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "verified_count": self.verified_count,
            "unverified_count": self.unverified_count,
            "precision": round(self.precision, 3),
            "citations": [
                {
                    "raw": c.raw_reference,
                    "file_path": c.file_path,
                    "line_start": c.line_start,
                    "line_end": c.line_end,
                    "symbol_name": c.symbol_name,
                    "is_verified": c.is_verified,
                    "matched_chunk_id": c.matched_chunk_id,
                }
                for c in self.citations
            ],
        }


class CitationVerifier:
    """Verifies that citations in generated LLM responses correspond to retrieved chunks."""

    # Patterns matching file path references in answers
    FILE_PATH_PATTERN = re.compile(
        r"(?:\[Source:\s*|in\s+|file\s+|from\s+)?([a-zA-Z0-9_\-./\\]+\.[a-zA-Z0-9]{1,6})(?:\s*\(?lines?\s*(\d+)(?:-(\d+))?\)?)?",
        re.IGNORECASE,
    )

    def verify(self, answer: str, context_chunks: list[Chunk]) -> CitationVerificationResult:
        if not answer.strip():
            return CitationVerificationResult()

        known_files: dict[str, Chunk] = {}
        for c in context_chunks:
            if c.file_path:
                norm = c.file_path.replace("\\", "/").lower()
                known_files[norm] = c
                base = norm.split("/")[-1]
                known_files[base] = c

        citations: list[Citation] = []
        seen_refs = set()

        for match in self.FILE_PATH_PATTERN.finditer(answer):
            raw_path = match.group(1).replace("\\", "/")
            # Filter common false positives like markdown extensions or URLs
            if raw_path.startswith("http") or raw_path in ("example.com", "github.com", "v1.0"):
                continue

            ref_key = raw_path.lower()
            if ref_key in seen_refs:
                continue
            seen_refs.add(ref_key)

            line_start = int(match.group(2)) if match.group(2) else None
            line_end = int(match.group(3)) if match.group(3) else line_start

            # Check verification
            is_verified = False
            matched_id = None

            norm_path = raw_path.lower()
            base_name = norm_path.split("/")[-1]

            if norm_path in known_files:
                is_verified = True
                matched_id = known_files[norm_path].chunk_id
            elif base_name in known_files:
                is_verified = True
                matched_id = known_files[base_name].chunk_id

            citations.append(
                Citation(
                    raw_reference=match.group(0).strip(),
                    file_path=raw_path,
                    line_start=line_start,
                    line_end=line_end,
                    is_verified=is_verified,
                    matched_chunk_id=matched_id,
                )
            )

        verified = sum(1 for c in citations if c.is_verified)
        unverified = len(citations) - verified
        precision = (verified / len(citations)) if citations else 1.0

        return CitationVerificationResult(
            citations=citations,
            verified_count=verified,
            unverified_count=unverified,
            precision=precision,
        )


def verify_answer_citations(answer: str, context_chunks: list[Chunk]) -> CitationVerificationResult:
    return CitationVerifier().verify(answer, context_chunks)
