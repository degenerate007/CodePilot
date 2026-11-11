"""AST, syntax-aware, and sliding-window code chunking logic."""

from __future__ import annotations

import ast
import re

from backend.core.models import Chunk, RawCommit, RawFile, hash_content, stable_chunk_id


class CodeChunker:
    """Splits source code and docs into structured Chunk objects for embedding and retrieval."""

    def __init__(self, window_size: int = 50, overlap: int = 10):
        self.window_size = window_size
        self.overlap = overlap

    def chunk_file(self, raw_file: RawFile) -> list[Chunk]:
        """Chunk a RawFile based on language and structured parsing."""
        if not raw_file.content.strip():
            return []

        lang = (raw_file.language or "").lower()

        if lang == "python":
            chunks = self._chunk_python(raw_file)
            if chunks:
                return chunks
        elif lang in ("javascript", "typescript", "jsx", "tsx"):
            chunks = self._chunk_javascript_typescript(raw_file)
            if chunks:
                return chunks
        elif lang in ("markdown", "rst", "docs"):
            chunks = self._chunk_markdown(raw_file)
            if chunks:
                return chunks

        return self._chunk_sliding_window(raw_file)

    # =========================================================================
    # Python AST Chunking
    # =========================================================================
    def _chunk_python(self, raw_file: RawFile) -> list[Chunk]:
        chunks: list[Chunk] = []
        try:
            tree = ast.parse(raw_file.content, filename=raw_file.path)
        except SyntaxError:
            return []

        lines = raw_file.content.splitlines()

        for node in ast.iter_child_nodes(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                chunk = self._create_ast_chunk(raw_file, node, lines, parent_class=None)
                if chunk:
                    chunks.append(chunk)

            elif isinstance(node, ast.ClassDef):
                # Class summary chunk
                class_summary = self._create_class_summary_chunk(raw_file, node, lines)
                if class_summary:
                    chunks.append(class_summary)

                # Method chunks
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        method_chunk = self._create_ast_chunk(
                            raw_file, item, lines, parent_class=node.name
                        )
                        if method_chunk:
                            chunks.append(method_chunk)

        return chunks

    def _create_ast_chunk(
        self,
        raw_file: RawFile,
        node: ast.FunctionDef | ast.AsyncFunctionDef,
        lines: list[str],
        parent_class: str | None = None,
    ) -> Chunk | None:
        start_line = node.lineno
        end_line = getattr(node, "end_lineno", start_line)

        code_snippet = "\n".join(lines[start_line - 1 : end_line])
        symbol = f"{parent_class}.{node.name}" if parent_class else node.name
        chunk_type = "method" if parent_class else "function"

        header = f"FILE: {raw_file.path} | LANGUAGE: {raw_file.language or 'python'} | SYMBOL: {symbol}"
        text_for_embedding = f"{header}\n\n{code_snippet}"

        cid = stable_chunk_id(
            repo_id=raw_file.repo_id,
            file_path=raw_file.path,
            symbol_name=symbol,
            start_line=start_line,
            chunk_type=chunk_type,
        )

        return Chunk(
            chunk_id=cid,
            chunk_type=chunk_type,
            text=text_for_embedding,
            file_path=raw_file.path,
            language=raw_file.language,
            symbol_name=symbol,
            parent_class=parent_class,
            start_line=start_line,
            end_line=end_line,
            commit_hash=raw_file.extra.get("commit_hash"),
            date=raw_file.extra.get("date"),
            content_hash=hash_content(text_for_embedding),
            extra={"raw_code": code_snippet},
        )

    def _create_class_summary_chunk(
        self,
        raw_file: RawFile,
        node: ast.ClassDef,
        lines: list[str],
    ) -> Chunk | None:
        start_line = node.lineno
        docstring = ast.get_docstring(node) or ""
        methods = [
            item.name
            for item in node.body
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]

        summary_text = f"class {node.name}:\n"
        if docstring:
            summary_text += f'    """{docstring}"""\n'
        summary_text += f"    # Methods: {', '.join(methods)}"

        header = f"FILE: {raw_file.path} | LANGUAGE: {raw_file.language or 'python'} | CLASS_SUMMARY: {node.name}"
        text_for_embedding = f"{header}\n\n{summary_text}"

        cid = stable_chunk_id(
            repo_id=raw_file.repo_id,
            file_path=raw_file.path,
            symbol_name=node.name,
            start_line=start_line,
            chunk_type="class_summary",
        )

        return Chunk(
            chunk_id=cid,
            chunk_type="class_summary",
            text=text_for_embedding,
            file_path=raw_file.path,
            language=raw_file.language,
            symbol_name=node.name,
            parent_class=None,
            start_line=start_line,
            end_line=node.end_lineno if hasattr(node, "end_lineno") else start_line,
            commit_hash=raw_file.extra.get("commit_hash"),
            date=raw_file.extra.get("date"),
            content_hash=hash_content(text_for_embedding),
            extra={"methods": methods, "docstring": docstring},
        )

    # =========================================================================
    # JavaScript & TypeScript Chunking
    # =========================================================================
    def _chunk_javascript_typescript(self, raw_file: RawFile) -> list[Chunk]:
        """Parse functions, classes, methods, and arrow functions from JS/TS code."""
        chunks: list[Chunk] = []
        lines = raw_file.content.splitlines()
        total_lines = len(lines)
        if total_lines == 0:
            return []

        # Find function declarations: (export)? (async)? function name(...)
        fn_pattern = re.compile(
            r"^\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s+([A-Za-z0-9_$]+)\s*\([^)]*\)(?:\s*:\s*[^{]+)?\s*\{?"
        )
        # Find arrow function assignments: (export)? const name = (async)? (...) =>
        arrow_pattern = re.compile(
            r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z0-9_$]+)(?:\s*:\s*[^=]+)?\s*=\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z0-9_$]+)(?:\s*:\s*[^=>]+)?\s*=>"
        )
        # Find class definitions: (export)? class Name
        class_pattern = re.compile(
            r"^\s*(?:export\s+(?:default\s+)?)?class\s+([A-Za-z0-9_$]+)"
        )
        # Class method pattern: (async)? (public|private)? methodName(...) (: type)? {
        method_pattern = re.compile(
            r"^\s+(?:async\s+)?(?:public\s+|private\s+|protected\s+)?([A-Za-z0-9_$]+)\s*\([^)]*\)(?:\s*:\s*[^{]+)?\s*\{"
        )

        current_class: str | None = None
        current_class_line: int = 1
        current_class_methods: list[str] = []

        i = 0
        while i < total_lines:
            line = lines[i]
            line_no = i + 1

            # Check class definition
            cls_match = class_pattern.match(line)
            if cls_match:
                cls_name = cls_match.group(1)
                current_class = cls_name
                current_class_line = line_no
                current_class_methods = []
                i += 1
                continue

            # Check method inside class
            if current_class:
                # If closing brace at column 0 or end of class
                if line.strip() == "}":
                    # Emit class summary
                    if current_class_methods:
                        summary_text = f"class {current_class} {{\n  // Methods: {', '.join(current_class_methods)}\n}}"
                        header = f"FILE: {raw_file.path} | LANGUAGE: {raw_file.language} | CLASS_SUMMARY: {current_class}"
                        text = f"{header}\n\n{summary_text}"
                        cid = stable_chunk_id(raw_file.repo_id, raw_file.path, current_class, current_class_line, "class_summary")
                        chunks.append(
                            Chunk(
                                chunk_id=cid,
                                chunk_type="class_summary",
                                text=text,
                                file_path=raw_file.path,
                                language=raw_file.language,
                                symbol_name=current_class,
                                parent_class=None,
                                start_line=current_class_line,
                                end_line=line_no,
                                commit_hash=raw_file.extra.get("commit_hash"),
                                date=raw_file.extra.get("date"),
                                content_hash=hash_content(text),
                                extra={"methods": list(current_class_methods)},
                            )
                        )
                    current_class = None
                    i += 1
                    continue

                m_match = method_pattern.match(line)
                if m_match:
                    m_name = m_match.group(1)
                    if m_name not in ("if", "for", "while", "switch", "catch"):
                        current_class_methods.append(m_name)
                        end_l = self._find_block_end(lines, i)
                        code_snippet = "\n".join(lines[i : end_l + 1])
                        symbol = f"{current_class}.{m_name}"
                        header = f"FILE: {raw_file.path} | LANGUAGE: {raw_file.language} | METHOD: {symbol}"
                        text = f"{header}\n\n{code_snippet}"
                        cid = stable_chunk_id(raw_file.repo_id, raw_file.path, symbol, line_no, "method")
                        chunks.append(
                            Chunk(
                                chunk_id=cid,
                                chunk_type="method",
                                text=text,
                                file_path=raw_file.path,
                                language=raw_file.language,
                                symbol_name=symbol,
                                parent_class=current_class,
                                start_line=line_no,
                                end_line=end_l + 1,
                                commit_hash=raw_file.extra.get("commit_hash"),
                                date=raw_file.extra.get("date"),
                                content_hash=hash_content(text),
                                extra={"raw_code": code_snippet},
                            )
                        )
                        i = end_l + 1
                        continue

            # Check function declaration
            fn_match = fn_pattern.match(line)
            if fn_match:
                fn_name = fn_match.group(1)
                end_l = self._find_block_end(lines, i)
                code_snippet = "\n".join(lines[i : end_l + 1])
                header = f"FILE: {raw_file.path} | LANGUAGE: {raw_file.language} | FUNCTION: {fn_name}"
                text = f"{header}\n\n{code_snippet}"
                cid = stable_chunk_id(raw_file.repo_id, raw_file.path, fn_name, line_no, "function")
                chunks.append(
                    Chunk(
                        chunk_id=cid,
                        chunk_type="function",
                        text=text,
                        file_path=raw_file.path,
                        language=raw_file.language,
                        symbol_name=fn_name,
                        parent_class=None,
                        start_line=line_no,
                        end_line=end_l + 1,
                        commit_hash=raw_file.extra.get("commit_hash"),
                        date=raw_file.extra.get("date"),
                        content_hash=hash_content(text),
                        extra={"raw_code": code_snippet},
                    )
                )
                i = end_l + 1
                continue

            # Check arrow function
            arr_match = arrow_pattern.match(line)
            if arr_match:
                fn_name = arr_match.group(1)
                end_l = self._find_block_end(lines, i)
                code_snippet = "\n".join(lines[i : end_l + 1])
                header = f"FILE: {raw_file.path} | LANGUAGE: {raw_file.language} | FUNCTION: {fn_name}"
                text = f"{header}\n\n{code_snippet}"
                cid = stable_chunk_id(raw_file.repo_id, raw_file.path, fn_name, line_no, "function")
                chunks.append(
                    Chunk(
                        chunk_id=cid,
                        chunk_type="function",
                        text=text,
                        file_path=raw_file.path,
                        language=raw_file.language,
                        symbol_name=fn_name,
                        parent_class=None,
                        start_line=line_no,
                        end_line=end_l + 1,
                        commit_hash=raw_file.extra.get("commit_hash"),
                        date=raw_file.extra.get("date"),
                        content_hash=hash_content(text),
                        extra={"raw_code": code_snippet},
                    )
                )
                i = end_l + 1
                continue

            i += 1

        return chunks

    def _find_block_end(self, lines: list[str], start_idx: int) -> int:
        """Find ending line of a braced block tracking brace depth."""
        depth = 0
        found_open = False
        for j in range(start_idx, min(len(lines), start_idx + 250)):
            for ch in lines[j]:
                if ch == "{":
                    depth += 1
                    found_open = True
                elif ch == "}":
                    depth -= 1
                    if found_open and depth <= 0:
                        return j
        return min(len(lines) - 1, start_idx + 40)

    # =========================================================================
    # Markdown & Documentation Chunking
    # =========================================================================
    def _chunk_markdown(self, raw_file: RawFile) -> list[Chunk]:
        """Split markdown documents into logical sections based on headers."""
        chunks: list[Chunk] = []
        lines = raw_file.content.splitlines()
        total_lines = len(lines)
        if total_lines == 0:
            return []

        heading_re = re.compile(r"^(#{1,6})\s+(.+)$")
        section_starts: list[tuple[int, str, int]] = []  # (line_idx, heading_text, level)

        for i, line in enumerate(lines):
            m = heading_re.match(line)
            if m:
                level = len(m.group(1))
                title = m.group(2).strip()
                section_starts.append((i, title, level))

        if not section_starts:
            # No headings, use sliding window
            return self._chunk_sliding_window(raw_file)

        heading_stack: list[tuple[int, str]] = []  # [(level, title)]

        for idx, (line_idx, title, level) in enumerate(section_starts):
            # Maintain breadcrumb stack
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, title))
            breadcrumb = " > ".join(t for _, t in heading_stack)

            # Determine section bounds
            next_line_idx = section_starts[idx + 1][0] if idx + 1 < len(section_starts) else total_lines
            section_content = "\n".join(lines[line_idx:next_line_idx]).strip()

            if not section_content:
                continue

            start_line = line_idx + 1
            end_line = next_line_idx

            header = f"FILE: {raw_file.path} | TYPE: doc | SECTION: {breadcrumb}"
            text = f"{header}\n\n{section_content}"

            cid = stable_chunk_id(
                repo_id=raw_file.repo_id,
                file_path=raw_file.path,
                symbol_name=breadcrumb,
                start_line=start_line,
                chunk_type="doc",
            )

            chunks.append(
                Chunk(
                    chunk_id=cid,
                    chunk_type="doc",
                    text=text,
                    file_path=raw_file.path,
                    language=raw_file.language or "markdown",
                    symbol_name=breadcrumb,
                    parent_class=None,
                    start_line=start_line,
                    end_line=end_line,
                    commit_hash=raw_file.extra.get("commit_hash"),
                    date=raw_file.extra.get("date"),
                    content_hash=hash_content(text),
                    extra={"breadcrumb": breadcrumb, "level": level},
                )
            )

        return chunks

    # =========================================================================
    # Fallback Sliding Window Chunking
    # =========================================================================
    def _chunk_sliding_window(self, raw_file: RawFile) -> list[Chunk]:
        chunks: list[Chunk] = []
        lines = raw_file.content.splitlines()
        total_lines = len(lines)

        if total_lines == 0:
            return []

        start = 0
        step = max(1, self.window_size - self.overlap)

        while start < total_lines:
            end = min(start + self.window_size, total_lines)
            code_snippet = "\n".join(lines[start:end])
            start_line = start + 1
            end_line = end

            header = f"FILE: {raw_file.path} | LANGUAGE: {raw_file.language or 'unknown'} | LINES: {start_line}-{end_line}"
            text_for_embedding = f"{header}\n\n{code_snippet}"

            cid = stable_chunk_id(
                repo_id=raw_file.repo_id,
                file_path=raw_file.path,
                symbol_name=None,
                start_line=start_line,
                chunk_type="code",
            )

            chunks.append(
                Chunk(
                    chunk_id=cid,
                    chunk_type="code",
                    text=text_for_embedding,
                    file_path=raw_file.path,
                    language=raw_file.language,
                    symbol_name=None,
                    parent_class=None,
                    start_line=start_line,
                    end_line=end_line,
                    commit_hash=raw_file.extra.get("commit_hash"),
                    date=raw_file.extra.get("date"),
                    content_hash=hash_content(text_for_embedding),
                    extra={"raw_code": code_snippet},
                )
            )

            if end == total_lines:
                break
            start += step

        return chunks

    def chunk_commit(self, raw_commit: RawCommit) -> Chunk:
        """Create a Chunk from a Git commit for history retrieval."""
        short_hash = raw_commit.commit_hash[:8]
        header = f"COMMIT: {short_hash} | AUTHOR: {raw_commit.author} | DATE: {raw_commit.date}"
        files_str = f"FILES CHANGED: {', '.join(raw_commit.files[:10])}" if raw_commit.files else ""
        diff_snippet = raw_commit.diff[:2000] if raw_commit.diff else ""
        text = f"{header}\nMESSAGE: {raw_commit.message}\n{files_str}\n\n{diff_snippet}".strip()

        cid = stable_chunk_id(
            repo_id=raw_commit.repo_id,
            file_path="git:commit",
            symbol_name=short_hash,
            start_line=1,
            chunk_type="commit",
        )

        return Chunk(
            chunk_id=cid,
            chunk_type="commit",
            text=text,
            file_path="git:commit",
            language="git-commit",
            symbol_name=short_hash,
            parent_class=None,
            start_line=1,
            end_line=len(text.splitlines()),
            commit_hash=raw_commit.commit_hash,
            date=raw_commit.date,
            content_hash=hash_content(text),
            extra={
                "author": raw_commit.author,
                "message": raw_commit.message,
                "files": raw_commit.files,
            },
        )
