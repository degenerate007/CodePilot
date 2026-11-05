"""SQLite Database Manager for CodePilot FastAPI backend."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from backend.core.config import get_settings

_lock = threading.RLock()  # Reentrant lock to allow nested get_db() calls
_connection: sqlite3.Connection | None = None


def get_db_path() -> Path:
    settings = get_settings()
    path = Path(settings.sqlite_db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def get_db_connection() -> sqlite3.Connection:
    global _connection
    if _connection is None:
        with _lock:
            if _connection is None:
                db_path = get_db_path()
                conn = sqlite3.connect(
                    str(db_path),
                    check_same_thread=False,
                    timeout=30.0,
                )
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA foreign_keys=ON")
                _connection = conn
    return _connection


@contextmanager
def get_db() -> Generator[sqlite3.Connection, None, None]:
    conn = get_db_connection()
    with _lock:
        yield conn


def init_db() -> None:
    """Initialize database tables and indexes."""
    with get_db() as conn:
        cursor = conn.cursor()

        # Users
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                first_name TEXT DEFAULT '',
                last_name TEXT DEFAULT '',
                username TEXT DEFAULT '',
                github_username TEXT DEFAULT '',
                github_access_token TEXT DEFAULT '',
                avatar_url TEXT DEFAULT '',
                is_verified INTEGER DEFAULT 0,
                is_active INTEGER DEFAULT 1,
                subscription_plan TEXT DEFAULT 'free',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)

        # Repositories
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS repositories (
                id TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL,
                name TEXT NOT NULL,
                description TEXT DEFAULT '',
                source_type TEXT DEFAULT 'upload',
                github_url TEXT DEFAULT '',
                github_id INTEGER,
                default_branch TEXT DEFAULT 'main',
                status TEXT DEFAULT 'pending',
                total_files INTEGER DEFAULT 0,
                total_chunks INTEGER DEFAULT 0,
                total_size_bytes INTEGER DEFAULT 0,
                languages_json TEXT DEFAULT '{}',
                last_indexed_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (owner_id) REFERENCES users(id) ON DELETE CASCADE
            )
        """)

        # Repository files
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS repository_files (
                id TEXT PRIMARY KEY,
                repository_id TEXT NOT NULL,
                file_path TEXT NOT NULL,
                file_name TEXT NOT NULL,
                language TEXT DEFAULT '',
                size_bytes INTEGER DEFAULT 0,
                content_hash TEXT DEFAULT '',
                line_count INTEGER DEFAULT 0,
                content TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (repository_id) REFERENCES repositories(id) ON DELETE CASCADE,
                UNIQUE(repository_id, file_path)
            )
        """)

        # Code chunks
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS code_chunks (
                id TEXT PRIMARY KEY,
                repository_id TEXT NOT NULL,
                file_path TEXT NOT NULL,
                language TEXT DEFAULT '',
                symbol_name TEXT,
                parent_class TEXT,
                start_line INTEGER DEFAULT 0,
                end_line INTEGER DEFAULT 0,
                chunk_type TEXT DEFAULT 'code',
                text TEXT NOT NULL,
                content_hash TEXT DEFAULT '',
                embedding_json TEXT,
                extra_json TEXT DEFAULT '{}',
                created_at TEXT NOT NULL,
                FOREIGN KEY (repository_id) REFERENCES repositories(id) ON DELETE CASCADE
            )
        """)

        # Conversations
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS conversations (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                repository_id TEXT,
                title TEXT DEFAULT 'New Conversation',
                is_archived INTEGER DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (repository_id) REFERENCES repositories(id) ON DELETE SET NULL
            )
        """)

        # Messages
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                context_chunks_json TEXT DEFAULT '[]',
                token_count INTEGER DEFAULT 0,
                model_used TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
            )
        """)

        # Notifications
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS notifications (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                notification_type TEXT NOT NULL,
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                is_read INTEGER DEFAULT 0,
                metadata_json TEXT DEFAULT '{}',
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
        """)

        # Analytics / Query Logs
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS query_logs (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                query_type TEXT NOT NULL,
                query_text TEXT NOT NULL,
                repository_id TEXT,
                results_count INTEGER DEFAULT 0,
                tokens_used INTEGER DEFAULT 0,
                latency_ms INTEGER DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
        """)

        # Indexing Jobs
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS indexing_jobs (
                id TEXT PRIMARY KEY,
                repository_id TEXT NOT NULL,
                status TEXT DEFAULT 'pending',
                job_type TEXT DEFAULT 'full',
                progress_percent REAL DEFAULT 0.0,
                total_files INTEGER DEFAULT 0,
                processed_files INTEGER DEFAULT 0,
                failed_files INTEGER DEFAULT 0,
                started_at TEXT NOT NULL,
                completed_at TEXT,
                FOREIGN KEY (repository_id) REFERENCES repositories(id) ON DELETE CASCADE
            )
        """)

        # Blacklisted tokens
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS blacklisted_tokens (
                token_hash TEXT PRIMARY KEY,
                created_at TEXT NOT NULL
            )
        """)

        # Create indexes
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_repo_owner ON repositories(owner_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_repo_files ON repository_files(repository_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_chunks_repo ON code_chunks(repository_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_chunks_file ON code_chunks(repository_id, file_path)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_conv_user ON conversations(user_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_msg_conv ON messages(conversation_id)")

        conn.commit()
