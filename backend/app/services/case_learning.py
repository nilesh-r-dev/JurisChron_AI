
import hashlib
import json
import logging
import re

from uuid import UUID
from fastapi import HTTPException
from pydantic import BaseModel, Field

from backend.app.services.feedback_learning import (
    connect, get_turn, decode, now
)

_loader = None


class CaseApproval(BaseModel):

    session_id: UUID
    turn_id: int = Field(gt=0)
    source_document_id: UUID
    page_number: int = Field(gt=0)
    quote: str = Field(min_length=15, max_length=1500)


def normalized(text):

    return " ".join(str(text or "").split())


def factual(question):

    return bool(
        len(question) <= 250
        and re.match(
            r"^(?:what|when|who|which|how much)\b",
            question, re.I
        )
        and not re.search(
            r"\b(?:should|legal|law|liability|liable|ruling|judg(?:e)?ment|"
            r"guilt|guilty|win|lose|outcome|predict|settle|strategy|compare|"
            r"difference|conflict|pdf|report|summarize|summarise|all|missing|"
            r"section|article)\b",
            question, re.I
        )
    )


def snapshot(case_id):

    if _loader is None:
        raise RuntimeError("Case loader not registered")

    records = _loader(case_id)

    if not isinstance(records, list) or not records:
        raise ValueError("No extracted records for this case")

    digest = hashlib.sha256(
        json.dumps(
            records,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":")
        ).encode("utf-8")
    ).hexdigest()

    return records, digest


def locate(records, document_id, page, quote):

    found = [
        r for r in records
        if str(r.get("source_document_id")) == document_id
        and r.get("page_number") == page
    ]

    if len(found) != 1 or not normalized(quote):
        return None

    record = found[0]

    text = normalized(" ".join(
        str(line.get("text") or "")
        for line in record.get("lines", [])
        if isinstance(line, dict)
    ))

    return record if normalized(quote) in text else None


def recall_case_evidence(request):

    case_id = str(getattr(request, "case_id", None) or "")
    q = str(getattr(request, "question", "") or "").strip()
    mode = str(getattr(request, "mode", "auto") or "auto")

    if not case_id or mode not in ("auto", "document") or not factual(q):
        return None

    if any(getattr(request, key, None) for key in (
        "previous_question",
        "compare_case_id",
        "source_document_id",
        "source_document_id_a",
        "source_document_id_b"
    )):
        return None

    try:

        with connect() as conn:

            rows = conn.execute("""
                SELECT c.*
                FROM jurischron_case_learning c
                JOIN chat_turns t ON t.id=c.turn_id
                JOIN chat_sessions s ON s.id=t.session_id
                JOIN jurischron_feedback f ON f.turn_id=t.id
                WHERE s.case_id=?
                AND f.status='approved'
                AND f.rating=-1
                AND trim(t.question)=?
                AND trim(t.context_question)=trim(t.question)
                ORDER BY f.updated_at DESC
            """, (case_id, q)).fetchall()

        if not rows:
            return None

        records, digest = snapshot(case_id)

        valid = [
            r for r in rows
            if r["records_hash"] == digest
            and locate(
                records,
                r["document_id"],
                r["page_number"],
                r["quote"]
            )
        ]

        if not valid:
            return None

        if len({
            (r["document_id"], r["page_number"], r["quote"])
            for r in valid
        }) != 1:
            return None

        r = valid[0]

        source = {
            "citation_id": "S1",
            "filename": r["filename"],
            "source_document_id": r["document_id"],
            "page_number": r["page_number"],
            "source_reference": f"Page {r['page_number']}",
            "quote": r["quote"]
        }

        return {
            "mode": "document",
            "action": "case_evidence_memory",
            "status": "ok",
            "answer": (
                f"Reviewed evidence excerpt: {r['quote']} [S1]\n"
                f"Source: {r['filename']}, Page {r['page_number']}\n\n"
                "Reused from approved case feedback. "
                "The saved extraction is unchanged; verify the complete page. "
                "This is not a legal conclusion."
            ),
            "sections": [],
            "sources": [source],
            "learning": {
                "method": "case_evidence_exact_match",
                "feedback_turn_id": r["turn_id"]
            }
        }

    except Exception:

        logging.getLogger(__name__).exception(
            "Case memory unavailable; using normal routing"
        )

        return None


def register_case_learning(app, load_records):

    global _loader

    _loader = load_records

    with connect() as conn:

        conn.execute("""
            CREATE TABLE IF NOT EXISTS jurischron_case_learning (
                turn_id INTEGER PRIMARY KEY
                    REFERENCES chat_turns(id) ON DELETE CASCADE,
                document_id TEXT NOT NULL,
                filename TEXT NOT NULL,
                page_number INTEGER NOT NULL,
                quote TEXT NOT NULL,
                records_hash TEXT NOT NULL
            )
        """)

    @app.post("/chat/case-learning/approve")
    def approve(req: CaseApproval):

        with connect() as conn:

            row = get_turn(
                conn, req.turn_id, str(req.session_id)
            )

            raw = decode(row)
            case_id = row["case_id"]

            if (
                not case_id
                or raw.get("mode") != "document"
                or raw.get("status") != "ok"
                or not factual(row["question"].strip())
                or (row["context_question"] or "").strip()
                    != row["question"].strip()
            ):
                raise HTTPException(
                    422,
                    "Only standalone factual case-document answers are eligible"
                )

            f = conn.execute(
                "SELECT rating FROM jurischron_feedback WHERE turn_id=?",
                (req.turn_id,)
            ).fetchone()

            if not f or f["rating"] != -1:
                raise HTTPException(
                    422,
                    "Submit negative feedback before approval"
                )

            try:

                records, digest = snapshot(case_id)

            except (RuntimeError, ValueError, OSError) as exc:

                raise HTTPException(
                    422, "Case records unavailable"
                ) from exc

            quote = normalized(req.quote)

            record = locate(
                records,
                str(req.source_document_id),
                req.page_number,
                quote
            )

            if not record:

                raise HTTPException(
                    422,
                    "Quote not found on the specified saved case page"
                )

            conn.execute("""
                INSERT INTO jurischron_case_learning
                (turn_id,document_id,filename,page_number,quote,records_hash)
                VALUES(?,?,?,?,?,?)
                ON CONFLICT(turn_id) DO UPDATE SET
                    document_id=excluded.document_id,
                    filename=excluded.filename,
                    page_number=excluded.page_number,
                    quote=excluded.quote,
                    records_hash=excluded.records_hash
            """, (
                req.turn_id,
                str(req.source_document_id),
                record["filename"],
                req.page_number,
                quote,
                digest
            ))

            conn.execute("""
                UPDATE jurischron_feedback
                SET status='approved',correction=?,updated_at=?
                WHERE turn_id=?
            """, (quote, now(), req.turn_id))

            return {
                "status": "approved",
                "turn_id": req.turn_id,
                "case_id": case_id,
                "filename": record["filename"],
                "page_number": req.page_number,
                "quote": quote,
                "verification": "exact_saved_extraction_match"
            }

    @app.get("/chat/case-learning/health")
    def health():

        with connect() as conn:

            count = conn.execute("""
                SELECT COUNT(*)
                FROM jurischron_case_learning c
                JOIN chat_turns t ON t.id=c.turn_id
                JOIN chat_sessions s ON s.id=t.session_id
                JOIN jurischron_feedback f ON f.turn_id=t.id
                WHERE f.status='approved'
                AND f.rating=-1
            """).fetchone()[0]

        return {
            "status": "ok",
            "approved_case_corrections": count,
            "method": "case_evidence_exact_match"
        }
