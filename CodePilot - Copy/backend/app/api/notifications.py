"""Notification endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from backend.app.dependencies import get_current_user
from backend.core.database import get_db

router = APIRouter(prefix="/notifications", tags=["Notifications"])


@router.get("/")
@router.get("")
def list_notifications(current_user: dict[str, Any] = Depends(get_current_user)):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM notifications WHERE user_id = ? ORDER BY created_at DESC LIMIT 50",
            (current_user["id"],),
        ).fetchall()

        notifications = [
            {
                "id": r["id"],
                "type": r["notification_type"],
                "title": r["title"],
                "message": r["message"],
                "is_read": bool(r["is_read"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    return {"status": "success", "results": notifications, "data": notifications}


@router.post("/{notification_id}/read/")
@router.post("/{notification_id}/read")
def mark_notification_read(
    notification_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    with get_db() as conn:
        row = conn.execute(
            "SELECT id FROM notifications WHERE id = ? AND user_id = ?",
            (notification_id, current_user["id"]),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found.")

        conn.execute("UPDATE notifications SET is_read = 1 WHERE id = ?", (notification_id,))
        conn.commit()

    return {"status": "success", "message": "Notification marked as read"}
