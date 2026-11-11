"""Security, hashing, and JWT utilities for CodePilot FastAPI backend."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from datetime import UTC, datetime
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from backend.core.config import get_settings
from backend.core.database import get_db

_DEFAULT_FERNET_KEY = "ZmDfcTF7_60GrrY167zsiPd67pEvs0aGOv2oasOM1Pg="


def _fernet() -> Fernet:
    key = get_settings().encryption_key or _DEFAULT_FERNET_KEY
    if isinstance(key, bytes):
        return Fernet(key)
    return Fernet(key.encode("utf-8"))


def encrypt_value(value: str) -> str:
    if not value:
        return value
    return _fernet().encrypt(value.encode("utf-8")).decode("utf-8")


def decrypt_value(encrypted_value: str) -> str:
    if not encrypted_value:
        return encrypted_value
    try:
        return _fernet().decrypt(encrypted_value.encode("utf-8")).decode("utf-8")
    except (InvalidToken, ValueError, Exception):
        return encrypted_value


def verify_github_webhook_signature(payload: bytes, signature_header: str | None, secret: str) -> bool:
    if not secret:
        return True
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header)


def hash_password(password: str) -> str:
    """Hash password using PBKDF2-HMAC-SHA256 with 100,000 rounds and a random salt."""
    salt = secrets.token_hex(16)
    iterations = 100000
    derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations)
    return f"pbkdf2:sha256:{iterations}${salt}${derived.hex()}"


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify password against PBKDF2 hash."""
    try:
        parts = hashed_password.split("$")
        if len(parts) != 3:
            return False
        meta, salt, hash_val = parts
        _, _, iterations_str = meta.split(":")
        iterations = int(iterations_str)
        derived = hashlib.pbkdf2_hmac("sha256", plain_password.encode("utf-8"), salt.encode("utf-8"), iterations)
        return hmac.compare_digest(derived.hex(), hash_val)
    except Exception:
        return False


def _b64encode_url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64decode_url(data: str) -> bytes:
    padding = "=" * (4 - (len(data) % 4)) if len(data) % 4 != 0 else ""
    return base64.urlsafe_b64decode((data + padding).encode("ascii"))


def create_jwt_token(payload: dict[str, Any], expires_seconds: int) -> str:
    """Create a standard RFC 7519 HMAC-SHA256 JWT."""
    settings = get_settings()
    header = {"alg": "HS256", "typ": "JWT"}
    now = int(time.time())

    token_payload = payload.copy()
    token_payload["iat"] = now
    token_payload["exp"] = now + expires_seconds
    token_payload["jti"] = secrets.token_hex(12)

    header_bytes = _b64encode_url(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    payload_bytes = _b64encode_url(json.dumps(token_payload, separators=(",", ":")).encode("utf-8"))

    signing_input = f"{header_bytes}.{payload_bytes}".encode("ascii")
    signature = hmac.new(settings.jwt_secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()
    sig_bytes = _b64encode_url(signature)

    return f"{header_bytes}.{payload_bytes}.{sig_bytes}"


def decode_jwt_token(token: str) -> dict[str, Any] | None:
    """Decode and verify an HMAC-SHA256 JWT."""
    settings = get_settings()
    try:
        parts = token.strip().split(".")
        if len(parts) != 3:
            return None

        header_b64, payload_b64, sig_b64 = parts
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        expected_sig = hmac.new(settings.jwt_secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()
        actual_sig = _b64decode_url(sig_b64)

        if not hmac.compare_digest(expected_sig, actual_sig):
            return None

        payload = json.loads(_b64decode_url(payload_b64).decode("utf-8"))

        # Check expiration
        now = int(time.time())
        if "exp" in payload and payload["exp"] < now:
            return None

        # Check blacklist
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        if is_token_blacklisted(token_hash):
            return None

        return payload
    except Exception:
        return None


def create_access_token(user_id: str, email: str) -> str:
    settings = get_settings()
    expires_seconds = settings.jwt_access_token_expire_minutes * 60
    return create_jwt_token(
        {"sub": user_id, "user_id": user_id, "email": email, "type": "access"},
        expires_seconds=expires_seconds,
    )


def create_refresh_token(user_id: str) -> str:
    settings = get_settings()
    expires_seconds = settings.jwt_refresh_token_expire_days * 86400
    return create_jwt_token(
        {"sub": user_id, "user_id": user_id, "type": "refresh"},
        expires_seconds=expires_seconds,
    )


def blacklist_token(token: str) -> None:
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    now_iso = datetime.now(UTC).isoformat()
    with get_db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO blacklisted_tokens (token_hash, created_at) VALUES (?, ?)",
            (token_hash, now_iso),
        )
        conn.commit()


def is_token_blacklisted(token_hash: str) -> bool:
    with get_db() as conn:
        row = conn.execute(
            "SELECT 1 FROM blacklisted_tokens WHERE token_hash = ?",
            (token_hash,),
        ).fetchone()
        return row is not None


def generate_verification_token(user_id: str) -> str:
    """Generate a signed email verification token valid for 24h."""
    payload = {"user_id": user_id, "type": "email_verify"}
    return create_jwt_token(payload, expires_seconds=86400)


def verify_email_token(token: str) -> str | None:
    """Verify email verification token and return user_id if valid."""
    data = decode_jwt_token(token)
    if not data or data.get("type") != "email_verify":
        return None
    return data.get("user_id")
