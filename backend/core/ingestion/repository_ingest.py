"""Repository ingestion: walks file tree, extracts archives, and builds RawFile contracts."""

from __future__ import annotations

import os
import shutil
import tarfile
import tempfile
import zipfile
from pathlib import Path

from backend.core.ingestion.file_filter import FileFilter
from backend.core.ingestion.language_detector import LanguageDetector
from backend.core.models import RawFile, hash_content


class RepositoryIngester:
    """Walks directories and extracts archives to produce RawFile objects."""

    def __init__(self, max_file_size: int = 1_048_576):
        self.file_filter = FileFilter(max_file_size=max_file_size)
        self.language_detector = LanguageDetector()

    def ingest_directory(self, root_dir: str | Path, repo_id: str) -> list[RawFile]:
        root_path = Path(root_dir)
        raw_files: list[RawFile] = []

        if not root_path.exists():
            return []

        for dirpath, dirnames, filenames in os.walk(root_path):
            # Prune excluded directories in-place
            dirnames[:] = [d for d in dirnames if not self._is_excluded_dir(d)]

            rel_dir = os.path.relpath(dirpath, root_path)
            if rel_dir == ".":
                rel_dir = ""

            for filename in filenames:
                rel_file_path = os.path.join(rel_dir, filename).replace("\\", "/") if rel_dir else filename
                full_path = Path(dirpath) / filename

                try:
                    size = full_path.stat().st_size
                except OSError:
                    continue

                if not self.file_filter.should_index(rel_file_path, size_bytes=size):
                    continue

                if self.file_filter.is_binary(full_path):
                    continue

                try:
                    with open(full_path, encoding="utf-8", errors="replace") as f:
                        content = f.read()
                except Exception:
                    continue

                lang = self.language_detector.detect(rel_file_path)
                c_hash = hash_content(content)

                raw_files.append(
                    RawFile(
                        repo_id=repo_id,
                        path=rel_file_path,
                        content=content,
                        language=lang,
                        size_bytes=size,
                        content_hash=c_hash,
                    )
                )

        return raw_files

    def extract_and_ingest_archive(self, archive_path: str | Path, repo_id: str) -> list[RawFile]:
        archive = Path(archive_path)
        temp_dir = tempfile.mkdtemp(prefix=f"codepilot_extract_{repo_id}_")

        try:
            if archive.name.lower().endswith(".zip"):
                with zipfile.ZipFile(archive, "r") as zf:
                    zf.extractall(temp_dir)
            elif archive.name.lower().endswith((".tar", ".tar.gz", ".tgz")):
                with tarfile.open(archive, "r:*") as tf:
                    tf.extractall(temp_dir)

            # Check if there is a single top-level folder
            items = os.listdir(temp_dir)
            target_dir = temp_dir
            if len(items) == 1 and os.path.isdir(os.path.join(temp_dir, items[0])):
                target_dir = os.path.join(temp_dir, items[0])

            return self.ingest_directory(target_dir, repo_id=repo_id)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def _is_excluded_dir(self, name: str) -> bool:
        from backend.core.ingestion.constants import EXCLUDED_DIRS
        return name in EXCLUDED_DIRS or name.startswith(".")
