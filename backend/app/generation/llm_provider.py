"""LLM Providers implementing the LLMProvider ABC."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from typing import Any

from backend.core.config import get_settings
from backend.core.interfaces import LLMProvider

logger = logging.getLogger(__name__)


class MockProvider(LLMProvider):
    """Mock LLM provider for testing and offline development."""

    def __init__(self, response: str = "This is a CodePilot AI response based on the provided codebase context."):
        self.response = response

    def generate(self, messages: list[dict], **kwargs: Any) -> str:
        return self.response

    def generate_stream(self, messages: list[dict], **kwargs: Any) -> Iterator[str]:
        words = self.response.split()
        for i, word in enumerate(words):
            yield word + (" " if i < len(words) - 1 else "")


class GroqProvider(LLMProvider):
    """Groq API provider (free tier development) using direct HTTP."""

    FALLBACK_MODELS = ["qwen/qwen3.8-27b", "openai/gpt-oss-20b"]

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        max_tokens: int = 2048,
        temperature: float = 0.1,
    ):
        settings = get_settings()
        self.api_key = api_key or settings.groq_api_key
        req_model = model or settings.groq_model
        # Map decommissioned models to active Groq models
        if req_model in ("llama-3.1-8b-instant", "mixtral-8x7b-32768", "gemma2-9b-it"):
            req_model = "qwen/qwen3.8-27b"
        self.model = req_model
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.base_url = "https://api.groq.com/openai/v1"

    def generate(self, messages: list[dict], **kwargs: Any) -> str:
        import requests

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        target_model = kwargs.get("model", self.model)
        if target_model in ("llama-3.1-8b-instant", "mixtral-8x7b-32768", "gemma2-9b-it"):
            target_model = "qwen/qwen3.8-27b"

        models_to_try = [target_model] + [m for m in self.FALLBACK_MODELS if m != target_model]

        last_exc = None
        for model_candidate in models_to_try:
            payload = {
                "model": model_candidate,
                "messages": messages,
                "max_tokens": kwargs.get("max_tokens", self.max_tokens),
                "temperature": kwargs.get("temperature", self.temperature),
            }
            try:
                resp = requests.post(
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    json=payload,
                    timeout=60,
                )
                if resp.status_code == 404:
                    logger.warning("Groq model %s returned 404, trying fallback", model_candidate)
                    continue
                resp.raise_for_status()
                data = resp.json()
                return data["choices"][0]["message"]["content"] or ""
            except Exception as exc:
                last_exc = exc
                continue

        if last_exc:
            raise last_exc
        return ""

    def generate_stream(self, messages: list[dict], **kwargs: Any) -> Iterator[str]:
        import requests

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        target_model = kwargs.get("model", self.model)
        if target_model in ("llama-3.1-8b-instant", "mixtral-8x7b-32768", "gemma2-9b-it"):
            target_model = "qwen/qwen3.8-27b"

        models_to_try = [target_model] + [m for m in self.FALLBACK_MODELS if m != target_model]

        for model_candidate in models_to_try:
            payload = {
                "model": model_candidate,
                "messages": messages,
                "max_tokens": kwargs.get("max_tokens", self.max_tokens),
                "temperature": kwargs.get("temperature", self.temperature),
                "stream": True,
            }
            try:
                resp = requests.post(
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    json=payload,
                    stream=True,
                    timeout=60,
                )
                if resp.status_code == 404:
                    logger.warning("Groq model %s returned 404, trying fallback", model_candidate)
                    continue
                resp.raise_for_status()
                for line in resp.iter_lines():
                    if not line:
                        continue
                    line_str = line.decode("utf-8") if isinstance(line, bytes) else line
                    line_str = line_str.strip()
                    if line_str.startswith("data: "):
                        line_str = line_str[6:].strip()
                    elif line_str.startswith("data:"):
                        line_str = line_str[5:].strip()
                    else:
                        continue
                    if line_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(line_str)
                        choices = chunk.get("choices", [])
                        if choices:
                            content = choices[0].get("delta", {}).get("content")
                            if content:
                                yield content
                    except Exception:
                        continue
                return
            except Exception:
                continue


class OpenAIProvider(LLMProvider):
    """OpenAI API provider using direct HTTP."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        max_tokens: int = 2048,
        temperature: float = 0.1,
    ):
        settings = get_settings()
        self.api_key = api_key or settings.openai_api_key
        self.model = model or settings.openai_model
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.base_url = "https://api.openai.com/v1"

    def generate(self, messages: list[dict], **kwargs: Any) -> str:
        import requests

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": kwargs.get("model", self.model),
            "messages": messages,
            "max_tokens": kwargs.get("max_tokens", self.max_tokens),
            "temperature": kwargs.get("temperature", self.temperature),
        }
        resp = requests.post(
            f"{self.base_url}/chat/completions",
            headers=headers,
            json=payload,
            timeout=60,
        )
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"] or ""

    def generate_stream(self, messages: list[dict], **kwargs: Any) -> Iterator[str]:
        import requests

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": kwargs.get("model", self.model),
            "messages": messages,
            "max_tokens": kwargs.get("max_tokens", self.max_tokens),
            "temperature": kwargs.get("temperature", self.temperature),
            "stream": True,
        }
        resp = requests.post(
            f"{self.base_url}/chat/completions",
            headers=headers,
            json=payload,
            stream=True,
            timeout=60,
        )
        resp.raise_for_status()
        for line in resp.iter_lines():
            if not line:
                continue
            line_str = line.decode("utf-8") if isinstance(line, bytes) else line
            line_str = line_str.strip()
            if line_str.startswith("data: "):
                line_str = line_str[6:].strip()
            elif line_str.startswith("data:"):
                line_str = line_str[5:].strip()
            else:
                continue
            if line_str == "[DONE]":
                break
            try:
                chunk = json.loads(line_str)
                choices = chunk.get("choices", [])
                if choices:
                    content = choices[0].get("delta", {}).get("content")
                    if content:
                        yield content
            except Exception:
                continue


class OllamaProvider(LLMProvider):
    """Ollama local LLM provider."""

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        max_tokens: int = 2048,
        temperature: float = 0.1,
    ):
        settings = get_settings()
        self.base_url = base_url or settings.ollama_base_url
        self.model = model or settings.ollama_model
        self.max_tokens = max_tokens
        self.temperature = temperature

    def generate(self, messages: list[dict], **kwargs: Any) -> str:
        import requests
        resp = requests.post(
            f"{self.base_url}/api/chat",
            json={
                "model": kwargs.get("model", self.model),
                "messages": messages,
                "stream": False,
                "options": {
                    "num_predict": kwargs.get("max_tokens", self.max_tokens),
                    "temperature": kwargs.get("temperature", self.temperature),
                },
            },
            timeout=60,
        )
        resp.raise_for_status()
        return resp.json().get("message", {}).get("content", "")

    def generate_stream(self, messages: list[dict], **kwargs: Any) -> Iterator[str]:
        import requests
        resp = requests.post(
            f"{self.base_url}/api/chat",
            json={
                "model": kwargs.get("model", self.model),
                "messages": messages,
                "stream": True,
            },
            stream=True,
            timeout=60,
        )
        resp.raise_for_status()
        for line in resp.iter_lines():
            if line:
                data = json.loads(line)
                c = data.get("message", {}).get("content", "")
                if c:
                    yield c


def get_llm_provider(name: str | None = None) -> LLMProvider:
    settings = get_settings()
    provider_name = (name or settings.llm_provider).lower()

    if provider_name == "groq" and settings.groq_api_key and not settings.groq_api_key.startswith("gsk_your"):
        return GroqProvider()
    elif provider_name == "openai" and settings.openai_api_key and not settings.openai_api_key.startswith("sk-your"):
        return OpenAIProvider()
    elif provider_name == "ollama":
        return OllamaProvider()
    else:
        return MockProvider()
