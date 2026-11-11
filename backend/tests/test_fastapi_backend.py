"""Comprehensive integration tests for the FastAPI CodePilot backend."""

from __future__ import annotations

import contextlib
import io
import zipfile

import pytest
from starlette.testclient import TestClient

from backend.app.main import app
from backend.core.database import get_db, init_db


@pytest.fixture(scope="module")
def client():
    """Create a single TestClient for the entire module to avoid hang on repeated lifespan starts."""
    init_db()
    with TestClient(app, raise_server_exceptions=True) as c:
        yield c


@pytest.fixture(autouse=True)
def setup_database():
    init_db()
    with get_db() as conn:
        for tbl in [
            "messages",
            "conversations",
            "code_chunks",
            "repository_files",
            "repositories",
            "notifications",
            "query_logs",
            "blacklisted_tokens",
            "users",
        ]:
            with contextlib.suppress(Exception):
                conn.execute(f"DELETE FROM {tbl}")
        conn.commit()


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"

    v1_resp = client.get("/api/v1/health/")
    assert v1_resp.status_code == 200
    assert v1_resp.json()["status"] == "healthy"


def test_auth_flow(client):
    # Register
    reg_payload = {
        "email": "testuser@example.com",
        "password": "Password123!",
        "first_name": "Test",
        "last_name": "User",
    }
    reg_resp = client.post("/api/v1/auth/register", json=reg_payload)
    assert reg_resp.status_code == 201
    reg_data = reg_resp.json()
    assert reg_data["status"] == "success"
    assert "access" in reg_data["data"]
    access_token = reg_data["data"]["access"]
    refresh_token = reg_data["data"]["refresh"]

    # Duplicate register rejected
    dup_resp = client.post("/api/v1/auth/register", json=reg_payload)
    assert dup_resp.status_code == 400

    # Login
    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": "testuser@example.com", "password": "Password123!"},
    )
    assert login_resp.status_code == 200
    login_data = login_resp.json()
    assert login_data["data"]["user"]["email"] == "testuser@example.com"

    # Profile GET
    headers = {"Authorization": f"Bearer {access_token}"}
    profile_resp = client.get("/api/v1/users/me", headers=headers)
    assert profile_resp.status_code == 200
    assert profile_resp.json()["data"]["first_name"] == "Test"

    # Profile PATCH
    patch_resp = client.patch(
        "/api/v1/users/me",
        json={"first_name": "UpdatedName"},
        headers=headers,
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["data"]["first_name"] == "UpdatedName"

    # Refresh token
    refresh_resp = client.post("/api/v1/auth/refresh", json={"refresh": refresh_token})
    assert refresh_resp.status_code == 200
    assert "access" in refresh_resp.json()

    # Change password
    cp_resp = client.post(
        "/api/v1/auth/password/change",
        json={"old_password": "Password123!", "new_password": "NewPassword456!"},
        headers=headers,
    )
    assert cp_resp.status_code == 200

    # Old password no longer works
    bad_login = client.post(
        "/api/v1/auth/login",
        json={"email": "testuser@example.com", "password": "Password123!"},
    )
    assert bad_login.status_code == 401

    # New password works
    good_login = client.post(
        "/api/v1/auth/login",
        json={"email": "testuser@example.com", "password": "NewPassword456!"},
    )
    assert good_login.status_code == 200


def test_repository_and_upload_flow(client):
    # Register user
    reg_resp = client.post(
        "/api/v1/auth/register",
        json={"email": "repo_user@example.com", "password": "Password123!"},
    )
    token = reg_resp.json()["data"]["access"]
    headers = {"Authorization": f"Bearer {token}"}

    # Create repo via JSON
    create_resp = client.post(
        "/api/v1/repositories/",
        json={"name": "demo-repo", "description": "Demo repo", "source_type": "upload"},
        headers=headers,
    )
    assert create_resp.status_code == 201
    repo_id = create_resp.json()["data"]["id"]

    # List repos
    list_resp = client.get("/api/v1/repositories/", headers=headers)
    assert list_resp.status_code == 200
    assert len(list_resp.json()["data"]) >= 1

    # Get repo
    get_resp = client.get(f"/api/v1/repositories/{repo_id}/", headers=headers)
    assert get_resp.status_code == 200
    assert get_resp.json()["data"]["name"] == "demo-repo"

    # Update repo
    patch_resp = client.patch(
        f"/api/v1/repositories/{repo_id}/",
        json={"name": "renamed-repo"},
        headers=headers,
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["data"]["name"] == "renamed-repo"

    # Upload ZIP repo
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "calculator.py",
            "def add(a: int, b: int) -> int:\n    \"\"\"Add two numbers.\"\"\"\n    return a + b\n\ndef subtract(a: int, b: int) -> int:\n    return a - b\n",
        )
        zf.writestr("README.md", "# Calculator\nA simple calculator package.\n")

    zip_buffer.seek(0)
    upload_resp = client.post(
        "/api/v1/repositories/upload/",
        data={"name": "calc-project", "description": "Calculator archive"},
        files={"file": ("calc.zip", zip_buffer, "application/zip")},
        headers=headers,
    )
    assert upload_resp.status_code == 201
    uploaded_repo_id = upload_resp.json()["data"]["id"]
    assert upload_resp.json()["data"]["status"] == "ready"
    assert upload_resp.json()["data"]["total_files"] >= 1

    # List files of uploaded repo
    files_resp = client.get(f"/api/v1/repositories/{uploaded_repo_id}/files/", headers=headers)
    assert files_resp.status_code == 200
    file_list = files_resp.json()["data"]
    assert len(file_list) >= 1
    calc_file = next(f for f in file_list if "calculator.py" in f["file_path"])

    # Get file content
    content_resp = client.get(
        f"/api/v1/repositories/{uploaded_repo_id}/files/{calc_file['id']}/content/",
        headers=headers,
    )
    assert content_resp.status_code == 200
    assert "def add" in content_resp.json()["data"]["content"]

    # Reindex
    reindex_resp = client.post(f"/api/v1/repositories/{uploaded_repo_id}/reindex/", headers=headers)
    assert reindex_resp.status_code == 200


def test_search_and_chat_flow(client):
    # Register user
    reg_resp = client.post(
        "/api/v1/auth/register",
        json={"email": "chat_user@example.com", "password": "Password123!"},
    )
    token = reg_resp.json()["data"]["access"]
    headers = {"Authorization": f"Bearer {token}"}

    # Upload repo with code
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "auth_service.py",
            "class AuthenticationService:\n    def login(self, username, password):\n        return True\n    def logout(self, user_id):\n        pass\n",
        )
    zip_buffer.seek(0)
    upload_resp = client.post(
        "/api/v1/repositories/upload/",
        data={"name": "auth-service"},
        files={"file": ("auth.zip", zip_buffer, "application/zip")},
        headers=headers,
    )
    repo_id = upload_resp.json()["data"]["id"]

    # Search
    search_resp = client.post(
        "/api/v1/embeddings/search/",
        json={"query": "authentication login user", "repository_ids": [repo_id]},
        headers=headers,
    )
    assert search_resp.status_code == 200
    search_results = search_resp.json()["data"]["results"]
    assert len(search_results) > 0

    # Chat conversation create
    conv_resp = client.post(
        "/api/v1/chat/conversations/",
        json={"repository_id": repo_id, "title": "Auth Discussion"},
        headers=headers,
    )
    assert conv_resp.status_code == 201
    conv_id = conv_resp.json()["data"]["id"]

    # Send message
    msg_resp = client.post(
        f"/api/v1/chat/conversations/{conv_id}/messages/",
        json={"content": "How does authentication login work?"},
        headers=headers,
    )
    assert msg_resp.status_code == 200
    msg_data = msg_resp.json()["data"]
    assert "user_message" in msg_data
    assert "assistant_message" in msg_data

    # List messages
    list_msgs = client.get(f"/api/v1/chat/conversations/{conv_id}/messages/list/", headers=headers)
    assert list_msgs.status_code == 200
    assert len(list_msgs.json()["data"]) >= 2

    # Stream message
    stream_resp = client.post(
        f"/api/v1/chat/conversations/{conv_id}/messages/stream/",
        json={"content": "Tell me about logout"},
        headers=headers,
    )
    assert stream_resp.status_code == 200
    assert "text/event-stream" in stream_resp.headers["content-type"]
    assert "data: " in stream_resp.text


def test_ai_features(client):
    reg_resp = client.post(
        "/api/v1/auth/register",
        json={"email": "ai_user@example.com", "password": "Password123!"},
    )
    token = reg_resp.json()["data"]["access"]
    headers = {"Authorization": f"Bearer {token}"}

    sample_code = "def fibonacci(n: int) -> int:\n    if n <= 1: return n\n    return fibonacci(n - 1) + fibonacci(n - 2)"

    # Explain
    explain_resp = client.post(
        "/api/v1/ai/explain/",
        json={"code": sample_code, "language": "python", "detail_level": "detailed"},
        headers=headers,
    )
    assert explain_resp.status_code == 200
    assert "content" in explain_resp.json()["data"]

    # Generate docs
    docs_resp = client.post(
        "/api/v1/ai/generate-docs/",
        json={"code": sample_code, "language": "python", "format": "markdown"},
        headers=headers,
    )
    assert docs_resp.status_code == 200
    assert "content" in docs_resp.json()["data"]

    # Generate tests
    tests_resp = client.post(
        "/api/v1/ai/generate-tests/",
        json={"code": sample_code, "language": "python", "framework": "pytest"},
        headers=headers,
    )
    assert tests_resp.status_code == 200
    assert "content" in tests_resp.json()["data"]

    # Detect bugs
    buggy_code = "def divide(a, b):\n    return a / b"
    bugs_resp = client.post(
        "/api/v1/ai/detect-bugs/",
        json={"code": buggy_code, "language": "python"},
        headers=headers,
    )
    assert bugs_resp.status_code == 200
    assert "content" in bugs_resp.json()["data"]


def test_analytics_and_notifications(client):
    reg_resp = client.post(
        "/api/v1/auth/register",
        json={"email": "analytics_user@example.com", "password": "Password123!"},
    )
    token = reg_resp.json()["data"]["access"]
    headers = {"Authorization": f"Bearer {token}"}

    # Dashboard
    dash_resp = client.get("/api/v1/analytics/dashboard/", headers=headers)
    assert dash_resp.status_code == 200
    assert "total_repositories" in dash_resp.json()["data"]

    # Usage
    usage_resp = client.get("/api/v1/analytics/usage/", headers=headers)
    assert usage_resp.status_code == 200

    # Activity
    activity_resp = client.get("/api/v1/analytics/activity/", headers=headers)
    assert activity_resp.status_code == 200

    # Notifications
    notif_resp = client.get("/api/v1/notifications/", headers=headers)
    assert notif_resp.status_code == 200
