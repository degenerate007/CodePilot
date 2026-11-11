.PHONY: setup dev test lint format clean

# Setup project dependencies
setup:
	cd backend && pip install -r requirements/development.txt
	cd frontend && npm install

# Start FastAPI backend
dev-backend:
	uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8000

# Start Frontend
dev-frontend:
	cd frontend && npm run dev

# Run backend tests
test:
	pytest backend/tests

# Run linter
lint:
	ruff check backend/app backend/core backend/tests

# Format code
format:
	ruff format backend/app backend/core backend/tests

# Clean up generated files
clean:
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete 2>/dev/null || true
	rm -rf backend/.pytest_cache backend/htmlcov backend/.coverage
