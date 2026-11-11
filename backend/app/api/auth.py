"""Authentication and user profile endpoints."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from backend.app.dependencies import get_current_user
from backend.app.schemas import (
    ChangePasswordRequest,
    ProfileUpdateRequest,
    RefreshTokenRequest,
    UserLoginRequest,
    UserRegisterRequest,
)
from backend.core.database import get_db
from backend.core.security import (
    blacklist_token,
    create_access_token,
    create_refresh_token,
    decode_jwt_token,
    generate_verification_token,
    hash_password,
    verify_email_token,
    verify_password,
)

router = APIRouter(tags=["Authentication"])


def _user_to_response(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "email": row["email"],
        "first_name": row.get("first_name", "") or "",
        "last_name": row.get("last_name", "") or "",
        "username": row.get("username", "") or row["email"],
        "github_username": row.get("github_username", "") or "",
        "avatar_url": row.get("avatar_url", "") or "",
        "is_verified": bool(row.get("is_verified", 0)),
        "subscription_plan": row.get("subscription_plan", "free") or "free",
        "created_at": row.get("created_at"),
    }


@router.post("/register", status_code=status.HTTP_201_CREATED)
@router.post("/accounts/auth/register/", status_code=status.HTTP_201_CREATED)
@router.post("/auth/register", status_code=status.HTTP_201_CREATED)
def register(payload: UserRegisterRequest):
    email = payload.email.lower().strip()
    with get_db() as conn:
        existing = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if existing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A user with this email already exists.",
            )

        user_id = str(uuid.uuid4())
        now = datetime.now(UTC).isoformat()
        pwd_hash = hash_password(payload.password)
        username = payload.username or email

        conn.execute(
            """
            INSERT INTO users (
                id, email, password_hash, first_name, last_name, username,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                email,
                pwd_hash,
                payload.first_name,
                payload.last_name,
                username,
                now,
                now,
            ),
        )
        conn.commit()

        user_row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        user_data = _user_to_response(dict(user_row))

    access_token = create_access_token(user_id=user_id, email=email)
    refresh_token = create_refresh_token(user_id=user_id)

    return {
        "status": "success",
        "data": {
            "user": user_data,
            "access": access_token,
            "refresh": refresh_token,
            "access_token": access_token,
            "refresh_token": refresh_token,
        },
    }


@router.post("/login")
@router.post("/accounts/auth/login/")
@router.post("/auth/login")
def login(payload: UserLoginRequest):
    email = payload.email.lower().strip()
    with get_db() as conn:
        user_row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if not user_row:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid credentials.",
            )
        user = dict(user_row)

    if not verify_password(payload.password, user["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials.",
        )

    if not user.get("is_active", 1):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated.",
        )

    access_token = create_access_token(user_id=user["id"], email=user["email"])
    refresh_token = create_refresh_token(user_id=user["id"])
    user_data = _user_to_response(user)

    return {
        "status": "success",
        "data": {
            "user": user_data,
            "access": access_token,
            "refresh": refresh_token,
            "access_token": access_token,
            "refresh_token": refresh_token,
        },
    }


@router.post("/refresh")
@router.post("/accounts/auth/refresh/")
@router.post("/auth/refresh")
def refresh_token(payload: RefreshTokenRequest):
    token_data = decode_jwt_token(payload.refresh)
    if not token_data or token_data.get("type") != "refresh":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token.",
        )

    user_id = token_data.get("user_id") or token_data.get("sub")
    with get_db() as conn:
        user_row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if not user_row:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not found.",
            )
        user = dict(user_row)

    new_access = create_access_token(user_id=user["id"], email=user["email"])
    new_refresh = create_refresh_token(user_id=user["id"])

    # Rotate old refresh token
    blacklist_token(payload.refresh)

    return {
        "access": new_access,
        "refresh": new_refresh,
        "access_token": new_access,
        "refresh_token": new_refresh,
    }


@router.post("/logout")
@router.post("/accounts/auth/logout/")
@router.post("/auth/logout")
def logout(payload: RefreshTokenRequest, current_user: dict[str, Any] = Depends(get_current_user)):
    blacklist_token(payload.refresh)
    return {"status": "success", "message": "Successfully logged out."}


@router.get("/profile")
@router.get("/accounts/profile/")
@router.get("/users/me")
def get_profile(current_user: dict[str, Any] = Depends(get_current_user)):
    return {
        "status": "success",
        "data": _user_to_response(current_user),
    }


@router.patch("/profile")
@router.patch("/accounts/profile/")
@router.patch("/users/me")
def update_profile(
    payload: ProfileUpdateRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    updates = []
    params = []

    if payload.first_name is not None:
        updates.append("first_name = ?")
        params.append(payload.first_name.strip())
    if payload.last_name is not None:
        updates.append("last_name = ?")
        params.append(payload.last_name.strip())
    if payload.avatar_url is not None:
        updates.append("avatar_url = ?")
        params.append(payload.avatar_url.strip())

    if updates:
        updates.append("updated_at = ?")
        params.append(datetime.now(UTC).isoformat())
        params.append(current_user["id"])

        with get_db() as conn:
            conn.execute(f"UPDATE users SET {', '.join(updates)} WHERE id = ?", params)
            conn.commit()
            updated_row = conn.execute("SELECT * FROM users WHERE id = ?", (current_user["id"],)).fetchone()
            user_data = _user_to_response(dict(updated_row))
    else:
        user_data = _user_to_response(current_user)

    return {"status": "success", "data": user_data}


@router.post("/password/change")
@router.post("/accounts/auth/password/change/")
@router.post("/auth/password/change")
def change_password(
    payload: ChangePasswordRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    if not verify_password(payload.old_password, current_user["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )

    new_hash = hash_password(payload.new_password)
    now = datetime.now(UTC).isoformat()
    with get_db() as conn:
        conn.execute(
            "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
            (new_hash, now, current_user["id"]),
        )
        conn.commit()

    return {"status": "success", "message": "Password changed successfully."}


@router.post("/accounts/auth/verify/send/")
def send_verification_email(current_user: dict[str, Any] = Depends(get_current_user)):
    token = generate_verification_token(current_user["id"])
    return {
        "status": "success",
        "message": "Verification email sent.",
        "data": {"token": token},
    }


@router.post("/accounts/auth/verify/")
def verify_email(payload: dict[str, str]):
    token = payload.get("token")
    if not token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Token is required.",
        )

    user_id = verify_email_token(token)
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired token.",
        )

    with get_db() as conn:
        conn.execute("UPDATE users SET is_verified = 1 WHERE id = ?", (user_id,))
        conn.commit()

    return {"status": "success", "message": "Email verified successfully."}
