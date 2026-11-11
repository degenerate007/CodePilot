"""File filtering logic for codebase ingestion."""

from __future__ import annotations

from pathlib import Path

from backend.core.ingestion.constants import (
    EXCLUDED_DIRS,
    EXCLUDED_EXTENSIONS,
    EXTENSION_LANGUAGE_MAP,
    MAX_FILE_SIZE,
)


class FileFilter:
    """Filters files to determine which should be indexed."""

    def __init__(self, max_file_size: int = MAX_FILE_SIZE):
        self.max_file_size = max_file_size

    def should_index(self, file_path: str, size_bytes: int | None = None) -> bool:
        normalized = file_path.replace("\\", "/").strip("/")
        parts = normalized.split("/")

        # Check directory exclusions
        for part in parts[:-1]:
            if part in EXCLUDED_DIRS or part.startswith("."):
                return False

        filename = parts[-1]
        if filename.startswith("."):
            return False

        ext = self.get_extension(filename)
        if ext in EXCLUDED_EXTENSIONS:
            return False

        if ext not in EXTENSION_LANGUAGE_MAP:
            return False

        return not (size_bytes is not None and size_bytes > self.max_file_size)

    def is_binary(self, file_path: str | Path) -> bool:
        """Heuristic check for binary content."""
        try:
            with open(file_path, "rb") as f:
                chunk = f.read(1024)
                if b"\x00" in chunk:
                    return True
            return False
        except Exception:
            return True

    @staticmethod
    def get_extension(file_path: str) -> str:
        if "." in file_path:
            return "." + file_path.rsplit(".", 1)[-1].lower()
        return ""
