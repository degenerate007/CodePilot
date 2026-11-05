#!/usr/bin/env python
"""CodePilot CLI runner for FastAPI backend."""

import os
import sys
from pathlib import Path

# Ensure root and backend directories are in sys.path
backend_dir = Path(__file__).resolve().parent
root_dir = backend_dir.parent
for p in (str(root_dir), str(backend_dir)):
    if p not in sys.path:
        sys.path.insert(0, p)


def main():
    args = sys.argv[1:]
    command = args[0] if args else "runserver"

    if command in ("runserver", "run", "start"):
        host = "0.0.0.0"
        port = 8000
        for i, a in enumerate(args):
            if ":" in a and not a.startswith("-"):
                parts = a.split(":")
                host, port = parts[0], int(parts[1])

        import uvicorn
        print(f"Starting CodePilot FastAPI server at http://{host}:{port} (Swagger docs: http://localhost:{port}/docs)...")
        uvicorn.run("app.main:app", host=host, port=port, reload=True)

    elif command in ("migrate", "makemigrations"):
        from backend.core.database import init_db
        init_db()
        print("FastAPI SQLite database schema initialized successfully. No Django migrations needed!")

    elif command in ("test", "pytest"):
        import pytest
        sys.exit(pytest.main(args[1:]))

    else:
        import uvicorn
        uvicorn.main()


if __name__ == "__main__":
    main()
