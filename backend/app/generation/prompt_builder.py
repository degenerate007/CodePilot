"""Prompt builder for RAG pipelines."""

from __future__ import annotations

from collections.abc import Sequence

from backend.app.generation.prompts import SYSTEM_RAG_PROMPT
from backend.core.models import Chunk


class PromptBuilder:
    """Builds chat message arrays with system instructions, context chunks, and history."""

    def __init__(self, system_prompt: str = SYSTEM_RAG_PROMPT, max_context_chars: int = 15000):
        self.system_prompt = system_prompt
        self.max_context_chars = max_context_chars

    def build_messages(
        self,
        query: str,
        context_chunks: Sequence[Chunk],
        conversation_history: list[dict[str, str]] | None = None,
        repository_name: str = "",
    ) -> list[dict[str, str]]:
        messages: list[dict[str, str]] = []

        system_content = self.system_prompt
        if repository_name:
            system_content += f"\nAssisting with repository: {repository_name}\n"

        messages.append({"role": "system", "content": system_content})

        if context_chunks:
            context_text = self._format_context(context_chunks)
            messages.append({"role": "system", "content": context_text})

        # Append last exchanges from conversation history
        if conversation_history:
            for item in conversation_history[-6:]:
                messages.append({"role": item["role"], "content": item["content"]})

        messages.append({"role": "user", "content": query})
        return messages

    def _format_context(self, chunks: Sequence[Chunk]) -> str:
        parts = ["--- RETRIEVED CODE CONTEXT ---"]
        current_len = 0

        for chunk in chunks:
            block = (
                f"\n[Source: {chunk.file_path} (lines {chunk.start_line}-{chunk.end_line}) | symbol: {chunk.symbol_name or 'block'}]\n"
                f"```{chunk.language or ''}\n{chunk.text}\n```"
            )
            if current_len + len(block) > self.max_context_chars:
                break
            parts.append(block)
            current_len += len(block)

        parts.append("\n--- END CONTEXT ---")
        return "\n".join(parts)
