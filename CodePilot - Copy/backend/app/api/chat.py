"""Chat conversation and RAG message endpoints with SSE streaming."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse

from backend.app.dependencies import get_current_user
from backend.app.generation.rag_pipeline import RAGPipeline
from backend.app.schemas import (
    ConversationCreateRequest,
    MessageCreateRequest,
)
from backend.core.database import get_db

router = APIRouter(tags=["Chat"])


def _conv_to_response(row: dict[str, Any], message_count: int = 0) -> dict[str, Any]:
    return {
        "id": row["id"],
        "title": row.get("title", "New Conversation") or "New Conversation",
        "repository_id": row.get("repository_id"),
        "repository_name": row.get("repo_name"),
        "is_archived": bool(row.get("is_archived", 0)),
        "message_count": message_count,
        "last_message_at": row.get("last_message_at") or row.get("created_at"),
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
    }


def _msg_to_response(row: dict[str, Any]) -> dict[str, Any]:
    sources = []
    if row.get("context_chunks_json"):
        try:
            sources = json.loads(row["context_chunks_json"])
        except Exception:
            sources = []

    return {
        "id": row["id"],
        "role": row["role"],
        "content": row["content"],
        "sources": sources,
        "token_count": row.get("token_count", 0) or 0,
        "model_used": row.get("model_used"),
        "created_at": row.get("created_at"),
    }


# =============================================================================
# Conversations
# =============================================================================
@router.get("/chat/conversations/")
@router.get("/chat/conversations")
@router.get("/conversations/")
@router.get("/conversations")
def list_conversations(
    repository_id: str | None = None,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    sql = """
        SELECT c.*, r.name as repo_name,
               (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) as message_count,
               (SELECT MAX(created_at) FROM messages m WHERE m.conversation_id = c.id) as last_message_at
        FROM conversations c
        LEFT JOIN repositories r ON c.repository_id = r.id
        WHERE c.user_id = ? AND c.is_archived = 0
    """
    params: list[Any] = [current_user["id"]]

    if repository_id:
        sql += " AND c.repository_id = ?"
        params.append(repository_id)

    sql += " ORDER BY c.updated_at DESC LIMIT 50"

    with get_db() as conn:
        rows = conn.execute(sql, params).fetchall()
        result = [_conv_to_response(dict(r), r["message_count"]) for r in rows]

    return {"status": "success", "data": result, "results": result}


@router.post("/chat/conversations/", status_code=status.HTTP_201_CREATED)
@router.post("/chat/conversations", status_code=status.HTTP_201_CREATED)
@router.post("/conversations/", status_code=status.HTTP_201_CREATED)
@router.post("/conversations", status_code=status.HTTP_201_CREATED)
def create_conversation(
    payload: ConversationCreateRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    repo_name = None
    if payload.repository_id:
        with get_db() as conn:
            repo = conn.execute(
                "SELECT name FROM repositories WHERE id = ? AND owner_id = ?",
                (payload.repository_id, current_user["id"]),
            ).fetchone()
            if not repo:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")
            repo_name = repo["name"]

    conv_id = str(uuid.uuid4())
    now = datetime.now(UTC).isoformat()
    title = payload.title or "New Conversation"

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO conversations (id, user_id, repository_id, title, is_archived, created_at, updated_at)
            VALUES (?, ?, ?, ?, 0, ?, ?)
            """,
            (conv_id, current_user["id"], payload.repository_id, title, now, now),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM conversations WHERE id = ?", (conv_id,)).fetchone()
        row_dict = dict(row)
        row_dict["repo_name"] = repo_name
        data = _conv_to_response(row_dict, 0)

    return {"status": "success", "data": data}


@router.get("/chat/conversations/{conv_id}/")
@router.get("/chat/conversations/{conv_id}")
@router.get("/conversations/{conv_id}/")
@router.get("/conversations/{conv_id}")
def get_conversation(
    conv_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT c.*, r.name as repo_name
            FROM conversations c
            LEFT JOIN repositories r ON c.repository_id = r.id
            WHERE c.id = ? AND c.user_id = ?
            """,
            (conv_id, current_user["id"]),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")

        msg_rows = conn.execute(
            "SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at ASC",
            (conv_id,),
        ).fetchall()

        messages = [_msg_to_response(dict(m)) for m in msg_rows]
        data = _conv_to_response(dict(row), len(messages))
        data["messages"] = messages

    return {"status": "success", "data": data}


@router.delete("/chat/conversations/{conv_id}/", status_code=status.HTTP_204_NO_CONTENT)
@router.delete("/chat/conversations/{conv_id}", status_code=status.HTTP_204_NO_CONTENT)
@router.delete("/conversations/{conv_id}/", status_code=status.HTTP_204_NO_CONTENT)
@router.delete("/conversations/{conv_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(
    conv_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    with get_db() as conn:
        row = conn.execute(
            "SELECT id FROM conversations WHERE id = ? AND user_id = ?",
            (conv_id, current_user["id"]),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")

        conn.execute("UPDATE conversations SET is_archived = 1 WHERE id = ?", (conv_id,))
        conn.commit()
    return None


# =============================================================================
# Messages
# =============================================================================
def _get_or_create_default_conv(user_id: str) -> str:
    with get_db() as conn:
        row = conn.execute(
            "SELECT id FROM conversations WHERE user_id = ? AND is_archived = 0 ORDER BY updated_at DESC LIMIT 1",
            (user_id,),
        ).fetchone()
        if row:
            return row["id"]

        repo = conn.execute("SELECT id FROM repositories WHERE owner_id = ? LIMIT 1", (user_id,)).fetchone()
        repo_id = repo["id"] if repo else None
        conv_id = str(uuid.uuid4())
        now = datetime.now(UTC).isoformat()
        conn.execute(
            """
            INSERT INTO conversations (id, user_id, repository_id, title, is_archived, created_at, updated_at)
            VALUES (?, ?, ?, 'New Conversation', 0, ?, ?)
            """,
            (conv_id, user_id, repo_id, now, now),
        )
        conn.commit()
        return conv_id


@router.post("/chat/conversations/messages/")
@router.post("/chat/conversations/messages")
@router.post("/conversations/messages/")
@router.post("/conversations/messages")
def send_message_fallback(
    payload: MessageCreateRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    conv_id = _get_or_create_default_conv(current_user["id"])
    return send_message(conv_id=conv_id, payload=payload, current_user=current_user)


@router.post("/chat/conversations/messages/stream/")
@router.post("/chat/conversations/messages/stream")
@router.post("/conversations/messages/stream/")
@router.post("/conversations/messages/stream")
def stream_message_fallback(
    payload: MessageCreateRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    conv_id = _get_or_create_default_conv(current_user["id"])
    return stream_message(conv_id=conv_id, payload=payload, current_user=current_user)


@router.post("/chat/conversations/{conv_id}/messages/")
@router.post("/chat/conversations/{conv_id}/messages")
@router.post("/conversations/{conv_id}/messages/")
@router.post("/conversations/{conv_id}/messages")
def send_message(
    conv_id: str,
    payload: MessageCreateRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    content = payload.content.strip()
    if not content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Message cannot be empty.")

    with get_db() as conn:
        conv_row = conn.execute(
            """
            SELECT c.*, r.name as repo_name
            FROM conversations c
            LEFT JOIN repositories r ON c.repository_id = r.id
            WHERE c.id = ? AND c.user_id = ?
            """,
            (conv_id, current_user["id"]),
        ).fetchone()
        if not conv_row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
        conv = dict(conv_row)

        # Get conversation history
        history_rows = conn.execute(
            "SELECT role, content FROM messages WHERE conversation_id = ? ORDER BY created_at DESC LIMIT 6",
            (conv_id,),
        ).fetchall()
        history = [{"role": r["role"], "content": r["content"]} for r in reversed(history_rows)]

        user_msg_id = str(uuid.uuid4())
        now = datetime.now(UTC).isoformat()
        conn.execute(
            """
            INSERT INTO messages (id, conversation_id, role, content, created_at)
            VALUES (?, ?, 'user', ?, ?)
            """,
            (user_msg_id, conv_id, content, now),
        )
        conn.commit()

    # Run RAG
    pipeline = RAGPipeline()
    rag_resp = pipeline.generate_response(
        query=content,
        repository_id=conv.get("repository_id"),
        conversation_history=history,
        repository_name=conv.get("repo_name", "") or "",
    )

    assistant_msg_id = str(uuid.uuid4())
    now_assist = datetime.now(UTC).isoformat()

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO messages (
                id, conversation_id, role, content, context_chunks_json, token_count, model_used, created_at
            ) VALUES (?, ?, 'assistant', ?, ?, ?, ?, ?)
            """,
            (
                assistant_msg_id,
                conv_id,
                rag_resp.content,
                json.dumps(rag_resp.sources),
                rag_resp.token_count,
                rag_resp.model_used,
                now_assist,
            ),
        )

        # Update title if it's the first message
        if conv["title"] == "New Conversation":
            new_title = content[:50]
            conn.execute("UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?", (new_title, now_assist, conv_id))
        else:
            conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now_assist, conv_id))

        conn.commit()

        u_row = conn.execute("SELECT * FROM messages WHERE id = ?", (user_msg_id,)).fetchone()
        a_row = conn.execute("SELECT * FROM messages WHERE id = ?", (assistant_msg_id,)).fetchone()

    return {
        "status": "success",
        "data": {
            "user_message": _msg_to_response(dict(u_row)),
            "assistant_message": _msg_to_response(dict(a_row)),
        },
    }


@router.get("/chat/conversations/{conv_id}/messages/list/")
@router.get("/chat/conversations/{conv_id}/messages")
@router.get("/conversations/{conv_id}/messages/")
@router.get("/conversations/{conv_id}/messages")
def list_messages(
    conv_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    with get_db() as conn:
        conv = conn.execute(
            "SELECT id FROM conversations WHERE id = ? AND user_id = ?",
            (conv_id, current_user["id"]),
        ).fetchone()
        if not conv:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")

        rows = conn.execute(
            "SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at ASC",
            (conv_id,),
        ).fetchall()
        msgs = [_msg_to_response(dict(r)) for r in rows]

    return {"status": "success", "data": msgs, "results": msgs}


@router.post("/chat/conversations/{conv_id}/messages/stream/")
@router.post("/chat/conversations/{conv_id}/messages/stream")
@router.post("/conversations/{conv_id}/messages/stream/")
@router.post("/conversations/{conv_id}/messages/stream")
def stream_message(
    conv_id: str,
    payload: MessageCreateRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    content = payload.content.strip()
    if not content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Message cannot be empty.")

    with get_db() as conn:
        conv_row = conn.execute(
            """
            SELECT c.*, r.name as repo_name
            FROM conversations c
            LEFT JOIN repositories r ON c.repository_id = r.id
            WHERE c.id = ? AND c.user_id = ?
            """,
            (conv_id, current_user["id"]),
        ).fetchone()
        if not conv_row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
        conv = dict(conv_row)

        history_rows = conn.execute(
            "SELECT role, content FROM messages WHERE conversation_id = ? ORDER BY created_at DESC LIMIT 6",
            (conv_id,),
        ).fetchall()
        history = [{"role": r["role"], "content": r["content"]} for r in reversed(history_rows)]

        user_msg_id = str(uuid.uuid4())
        now = datetime.now(UTC).isoformat()
        conn.execute(
            "INSERT INTO messages (id, conversation_id, role, content, created_at) VALUES (?, ?, 'user', ?, ?)",
            (user_msg_id, conv_id, content, now),
        )
        conn.commit()

    pipeline = RAGPipeline()

    def event_stream():
        full_content = ""
        sources = []
        try:
            for event in pipeline.generate_response_stream(
                query=content,
                repository_id=conv.get("repository_id"),
                conversation_history=history,
                repository_name=conv.get("repo_name", "") or "",
            ):
                if event["type"] == "sources":
                    sources = event["sources"]
                    yield f"data: {json.dumps(event)}\n\n"
                elif event["type"] == "chunk":
                    full_content += event["content"]
                    yield f"data: {json.dumps(event)}\n\n"
                elif event["type"] == "done":
                    # Save assistant message to DB
                    assist_id = str(uuid.uuid4())
                    now_done = datetime.now(UTC).isoformat()
                    with get_db() as conn:
                        conn.execute(
                            """
                            INSERT INTO messages (
                                id, conversation_id, role, content, context_chunks_json, token_count, model_used, created_at
                            ) VALUES (?, ?, 'assistant', ?, ?, ?, ?, ?)
                            """,
                            (
                                assist_id,
                                conv_id,
                                full_content,
                                json.dumps(sources),
                                event.get("token_count", 0),
                                event.get("model_used", ""),
                                now_done,
                            ),
                        )
                        if conv["title"] == "New Conversation":
                            conn.execute("UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?", (content[:50], now_done, conv_id))
                        else:
                            conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now_done, conv_id))
                        conn.commit()

                    yield f"data: {json.dumps(event)}\n\n"
        except Exception as e:
            yield f"data: {json.dumps({'type': 'error', 'message': str(e)})}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
