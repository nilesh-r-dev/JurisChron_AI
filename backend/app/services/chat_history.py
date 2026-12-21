
import json
import os
import sqlite3

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import HTTPException, Query
from pydantic import BaseModel, Field

DB = (
    Path(os.environ.get("LOCALAPPDATA") or Path.home())
    / "JurisChron_AI"
    / "chat_sessions.db"
)


class NewChat(BaseModel):
    case_id: UUID | None = None
    title: str | None = Field(default=None, max_length=100)


class RenameChat(BaseModel):
    title: str = Field(min_length=1, max_length=100)


@contextmanager
def connect():

    if not DB.is_file():
        raise RuntimeError("Existing chat database not found")

    conn = sqlite3.connect(DB, timeout=15)

    conn.row_factory = sqlite3.Row

    conn.execute("PRAGMA foreign_keys=ON")

    try:
        with conn:
            yield conn
    finally:
        conn.close()


def ensure_schema():

    with connect() as conn:

        expected = [
            ("chat_sessions", {"id", "case_id", "created_at"}),
            (
                "chat_turns",
                {
                    "id",
                    "session_id",
                    "question",
                    "context_question",
                    "response_json",
                    "created_at"
                }
            )
        ]

        for table, required in expected:

            columns = {
                row["name"]
                for row in conn.execute(
                    f"PRAGMA table_info({table})"
                )
            }

            if not required <= columns:
                raise RuntimeError(
                    f"Unexpected schema for {table}"
                )

        conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_session_titles (
                session_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                FOREIGN KEY(session_id)
                    REFERENCES chat_sessions(id)
                    ON DELETE CASCADE
            )
        """)

        conn.execute("""
            CREATE INDEX IF NOT EXISTS
                idx_jurischron_chat_turn_session
            ON chat_turns(session_id, id)
        """)


SESSION_SQL = """
SELECT
    s.id AS session_id,
    s.case_id,
    s.created_at,
    t.title AS custom_title,

    COALESCE(
        (
            SELECT MAX(m.created_at)
            FROM chat_turns m
            WHERE m.session_id=s.id
        ),
        s.created_at
    ) AS updated_at,

    (
        SELECT COUNT(*)
        FROM chat_turns m
        WHERE m.session_id=s.id
    ) AS turn_count,

    (
        SELECT m.question
        FROM chat_turns m
        WHERE m.session_id=s.id
        ORDER BY m.id
        LIMIT 1
    ) AS first_question

FROM chat_sessions s

LEFT JOIN chat_session_titles t
    ON t.session_id=s.id
"""


def clean_title(value):

    title = " ".join(str(value or "").split())

    if not title:
        raise HTTPException(422, "Title cannot be blank")

    return title


def session_info(row):

    data = dict(row)

    custom = data.pop("custom_title")
    first = data.pop("first_question")

    title = (
        custom
        or " ".join(str(first or "").split())
        or "New chat"
    )

    data["title"] = (
        title if len(title) <= 100
        else title[:97].rstrip() + "..."
    )

    return data


def get_session(conn, session_id):

    row = conn.execute(
        SESSION_SQL + " WHERE s.id=?",
        (session_id,)
    ).fetchone()

    if row is None:
        raise HTTPException(404, "Chat session not found")

    return session_info(row)


def register_chat_history(app):

    ensure_schema()

    @app.post("/chat/sessions", status_code=201)
    def new_chat(request: NewChat):

        session = str(uuid4())

        title = (
            clean_title(request.title)
            if request.title is not None
            else None
        )

        with connect() as conn:

            conn.execute("""
                INSERT INTO chat_sessions(
                    id, case_id, created_at
                )
                VALUES (?, ?, ?)
            """, (
                session,
                str(request.case_id)
                if request.case_id else None,
                datetime.now(timezone.utc).isoformat(
                    timespec="microseconds"
                )
            ))

            if title:

                conn.execute("""
                    INSERT INTO chat_session_titles(
                        session_id, title
                    )
                    VALUES (?, ?)
                """, (session, title))

            return get_session(conn, session)

    @app.get("/chat/sessions")
    def list_chats(
        limit: int = Query(50, ge=1, le=200),
        offset: int = Query(0, ge=0)
    ):

        with connect() as conn:

            rows = conn.execute(
                SESSION_SQL
                + " ORDER BY updated_at DESC, s.id LIMIT ? OFFSET ?",
                (limit, offset)
            ).fetchall()

            total = conn.execute(
                "SELECT COUNT(*) FROM chat_sessions"
            ).fetchone()[0]

            return {
                "total": total,
                "sessions": [
                    session_info(row) for row in rows
                ]
            }

    @app.get("/chat/sessions/{session_id}")
    def open_chat(session_id: str):

        with connect() as conn:

            info = get_session(conn, session_id)

            rows = conn.execute("""
                SELECT
                    question,
                    context_question,
                    response_json,
                    created_at
                FROM chat_turns
                WHERE session_id=?
                ORDER BY id
            """, (session_id,)).fetchall()

            messages = []

            for row in rows:

                try:
                    raw = json.loads(row["response_json"])

                except (ValueError, TypeError):

                    raw = {
                        "status": "unreadable",
                        "answer": "Saved response is unreadable."
                    }

                if not isinstance(raw, dict):

                    raw = {
                        "status": "unreadable",
                        "answer": "Unexpected response format."
                    }

                messages.append({
                    "question": row["question"],
                    "context_question": row["context_question"],
                    "answer": raw.get("answer", ""),
                    "response": raw,
                    "created_at": row["created_at"]
                })

            return {
                **info,
                "messages": messages
            }

    @app.patch("/chat/sessions/{session_id}")
    def rename_chat(
        session_id: str,
        request: RenameChat
    ):

        title = clean_title(request.title)

        with connect() as conn:

            get_session(conn, session_id)

            conn.execute("""
                INSERT INTO chat_session_titles(
                    session_id, title
                )
                VALUES (?, ?)
                ON CONFLICT(session_id)
                DO UPDATE SET title=excluded.title
            """, (session_id, title))

            return get_session(conn, session_id)

    @app.delete("/chat/sessions/{session_id}")
    def delete_chat(session_id: str):

        with connect() as conn:

            get_session(conn, session_id)

            conn.execute(
                "DELETE FROM chat_turns WHERE session_id=?",
                (session_id,)
            )

            conn.execute(
                "DELETE FROM chat_session_titles WHERE session_id=?",
                (session_id,)
            )

            conn.execute(
                "DELETE FROM chat_sessions WHERE id=?",
                (session_id,)
            )

        return {
            "status": "deleted",
            "session_id": session_id
        }
