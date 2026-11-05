"""Query-type labels and LLM/heuristic QueryRouter classifier."""

from __future__ import annotations

import logging
import re
from enum import StrEnum

from backend.core.interfaces import LLMProvider

logger = logging.getLogger(__name__)


class QueryType(StrEnum):
    CODE = "code"
    HISTORY = "history"
    DOCS = "docs"
    MIXED = "mixed"


ROUTER_SYSTEM_PROMPT = """You are a query classifier for a code repository assistant.
Classify the user's query into exactly one of these categories:
- code: Questions about source code, implementation, functions, classes, logic, syntax, APIs, or debugging.
- history: Questions about git commits, authors, change history, when things were added/modified, or git log.
- docs: Questions about documentation, README, setup instructions, architecture overview, guides, or licenses.
- mixed: Questions that combine multiple categories or don't fit cleanly into one.

Respond with ONLY the category name in lowercase (code, history, docs, or mixed). Do not include any other text."""


class QueryRouter:
    """Classifies queries into code, history, docs, or mixed using LLM with heuristic fallback."""

    def __init__(self, llm_provider: LLMProvider | None = None):
        self._llm = llm_provider

    def classify(self, query: str) -> QueryType:
        """Classify query, attempting LLM classification first with heuristic fallback."""
        cleaned = query.strip()
        if not cleaned:
            return QueryType.CODE

        # Try heuristic first for very clear signals to save latency
        fast_result = self._classify_fast_heuristic(cleaned)
        if fast_result is not None:
            return fast_result

        # If LLM available, try LLM classification
        try:
            llm_result = self._classify_llm(cleaned)
            if llm_result is not None:
                return llm_result
        except Exception as exc:
            logger.debug("LLM query classification failed (%s), using heuristic", exc)

        return self._classify_heuristic(cleaned)

    def _classify_fast_heuristic(self, query: str) -> QueryType | None:
        """Quick pattern check for unambiguous queries."""
        q_lower = query.lower()
        # Explicit git/history queries
        if re.search(r"\b(who (wrote|changed|authored|committed)|git (log|blame|diff)|recent commits?|last commit)\b", q_lower):
            return QueryType.HISTORY
        # Explicit docs queries
        if re.search(r"\b(readme|install(ation)? guide|how to install|license info)\b", q_lower):
            return QueryType.DOCS
        return None

    def _classify_llm(self, query: str) -> QueryType | None:
        if self._llm is None:
            from backend.app.generation.llm_provider import MockProvider, get_llm_provider

            provider = get_llm_provider()
            # Don't call mock provider for classification
            if isinstance(provider, MockProvider):
                return None
            self._llm = provider

        messages = [
            {"role": "system", "content": ROUTER_SYSTEM_PROMPT},
            {"role": "user", "content": query},
        ]
        response = self._llm.generate(messages, max_tokens=10, temperature=0.0).strip().lower()

        for qt in QueryType:
            if qt.value in response:
                return qt
        return None

    def _classify_heuristic(self, query: str) -> QueryType:
        """Rule-based heuristic classifier based on keyword scoring."""
        q_lower = query.lower()

        history_keywords = {
            "commit", "history", "author", "blame", "revert", "changed",
            "modified", "git", "log", "diff", "pull request", "pr", "merged",
            "release", "version", "when was", "who added",
        }
        docs_keywords = {
            "readme", "documentation", "doc", "docs", "guide", "tutorial",
            "setup", "install", "installation", "license", "overview",
            "architecture", "how to use", "getting started", "prerequisite",
        }
        code_keywords = {
            "function", "class", "method", "def ", "import", "error", "bug",
            "variable", "syntax", "parameter", "return", "algorithm", "call",
            "endpoint", "controller", "service", "model", "type", "interface",
            "exception", "handle", "async", "await", "test",
        }

        words = set(re.findall(r"\b[a-z_]+\b", q_lower))

        def _count_matches(keywords: set[str]) -> int:
            count = 0
            for kw in keywords:
                if " " in kw:
                    if re.search(rf"\b{re.escape(kw)}\b", q_lower):
                        count += 1
                elif kw in words:
                    count += 1
            return count

        score_history = _count_matches(history_keywords)
        score_docs = _count_matches(docs_keywords)
        score_code = _count_matches(code_keywords)

        # Check for mixed
        scores = [("history", score_history), ("docs", score_docs), ("code", score_code)]
        scores.sort(key=lambda x: x[1], reverse=True)

        if scores[0][1] == 0:
            return QueryType.CODE  # Default for repo assistant

        # If top two scores are both > 0 and close, classify as mixed
        if scores[0][1] > 0 and scores[1][1] > 0 and (scores[0][1] - scores[1][1] <= 1):
            return QueryType.MIXED

        best = scores[0][0]
        if best == "history":
            return QueryType.HISTORY
        elif best == "docs":
            return QueryType.DOCS
        return QueryType.CODE


def route_query(query: str, llm_provider: LLMProvider | None = None) -> QueryType:
    """Convenience function to classify query."""
    return QueryRouter(llm_provider=llm_provider).classify(query)
