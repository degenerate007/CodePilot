"""Language detection based on file extensions."""

from __future__ import annotations

from backend.core.ingestion.constants import EXTENSION_LANGUAGE_MAP


class LanguageDetector:
    """Detects programming language from file paths."""

    def detect(self, file_path: str) -> str:
        if "." in file_path:
            ext = "." + file_path.rsplit(".", 1)[-1].lower()
            return EXTENSION_LANGUAGE_MAP.get(ext, "unknown")
        return "unknown"
