
import asyncio
import json
import logging
import math
import re

from urllib.request import Request, urlopen

from backend.app.services import ollama_service

from backend.app.services.case_learning import snapshot, locate

from backend.app.services.feedback_learning import connect

MIN_SIMILARITY = 0.75

PATTERNS = {

    "contract_total": [

        r"(?:what is|what's|tell me|state|give me) (?:the )?(?:(?:total|agreed|recorded) )?contract (?:value|amount|price|consideration)",

        r"(?:what is|what's|tell me|state|give me) (?:the )?(?:total )?(?:value|amount|price) of (?:the )?contract",

        r"(?:how much is|what is) (?:the )?contract worth"
    ],

    "case_number": [
        r"(?:what is|what's|tell me|state) (?:the )?case number"
    ],

    "petitioner": [
        r"(?:who is|who's|what is the name of) (?:the )?petitioner"
    ],

    "respondent": [
        r"(?:who is|who's|what is the name of) (?:the )?respondent"
    ],

    "total_paid": [
        r"(?:what is|what's|tell me|state) (?:the )?total amount paid",
        r"how much (?:has been|was) paid in total"
    ],

    "outstanding_balance": [
        r"(?:what is|what's|tell me|state) (?:the )?outstanding balance",
        r"how much (?:is|remains) outstanding"
    ]
}

def intent(question):

    q = " ".join(
        str(question or "").casefold().split()
    ).rstrip("?.!")

    q = re.sub(r"^please ", "", q)

    q = re.sub(
        r" (?:in|for) (?:my|this|the selected) case$",
        "",
        q
    )

    for key, patterns in PATTERNS.items():

        if any(re.fullmatch(p, q) for p in patterns):
            return key

    return None

def similarity(a, b):

    url = str(
        getattr(
            ollama_service,
            "OLLAMA_URL",
            "http://127.0.0.1:11434"
        )
    ).rstrip("/")

    model = getattr(
        ollama_service,
        "EMBEDDING_MODEL",
        "nomic-embed-text"
    )

    request = Request(
        url + "/api/embed",
        data=json.dumps({
            "model": model,
            "input": [a, b]
        }).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST"
    )

    with urlopen(request, timeout=15) as response:
        vectors = json.load(response)["embeddings"]

    if len(vectors) != 2:
        return None

    x, y = vectors

    if not x or len(x) != len(y):
        return None

    if not all(math.isfinite(v) for v in x+y):
        return None

    denominator = (
        math.sqrt(sum(v*v for v in x))
        * math.sqrt(sum(v*v for v in y))
    )

    if not denominator:
        return None

    return sum(v*w for v,w in zip(x,y)) / denominator

def lookup(request):

    q = str(getattr(request, "question", "") or "").strip()

    case_id = str(getattr(request, "case_id", None) or "")

    mode = str(getattr(request, "mode", "auto") or "auto")

    key = intent(q)

    if (
        not key
        or not case_id
        or mode not in ("auto", "document")
    ):
        return None

    if any(getattr(request, k, None) for k in (
        "previous_question",
        "compare_case_id",
        "source_document_id",
        "source_document_id_a",
        "source_document_id_b"
    )):
        return None

    with connect() as conn:

        rows = conn.execute("""
            SELECT c.*, t.question
            FROM jurischron_case_learning c
            JOIN chat_turns t ON t.id=c.turn_id
            JOIN chat_sessions s ON s.id=t.session_id
            JOIN jurischron_feedback f ON f.turn_id=t.id
            WHERE s.case_id=?
            AND f.status='approved'
            AND f.rating=-1
            AND trim(t.context_question)=trim(t.question)
            ORDER BY f.updated_at DESC
        """, (case_id,)).fetchall()

    relevant = [
        r for r in rows
        if intent(r["question"]) == key
    ]

    if not relevant:
        return None

    if any(r["question"].strip() == q for r in relevant):
        return None

    records, digest = snapshot(case_id)

    valid = [
        r for r in relevant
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

    row = valid[0]

    score = similarity(q, row["question"])

    if (
        score is None
        or not math.isfinite(score)
        or score < MIN_SIMILARITY
    ):
        return None

    with connect() as conn:

        current = conn.execute("""
            SELECT c.*, t.question
            FROM jurischron_case_learning c
            JOIN jurischron_feedback f ON f.turn_id=c.turn_id
            JOIN chat_turns t ON t.id=c.turn_id
            JOIN chat_sessions s ON s.id=t.session_id
            WHERE c.turn_id=?
            AND f.status='approved'
            AND f.rating=-1
            AND s.case_id=?
        """, (row["turn_id"], case_id)).fetchone()

    if current is None or dict(current) != dict(row):
        return None

    _, current_hash = snapshot(case_id)

    if current_hash != digest:
        return None

    source = {
        "citation_id": "S1",
        "filename": row["filename"],
        "source_document_id": row["document_id"],
        "page_number": row["page_number"],
        "source_reference": f"Page {row['page_number']}",
        "quote": row["quote"]
    }

    return {

        "mode": "document",

        "action": "case_evidence_memory",

        "status": "ok",

        "answer": (
            f"Reviewed evidence excerpt: {row['quote']} [S1]\n"
            f"Source: {row['filename']}, Page {row['page_number']}\n\n"
            "Reused approved evidence for an equivalent factual question. "
            "Verify the complete page. This is not a legal conclusion."
        ),

        "sections": [],

        "sources": [source],

        "learning": {
            "method": "case_evidence_semantic_match",
            "feedback_turn_id": row["turn_id"],
            "intent": key,
            "similarity": round(score, 4),
            "matched_question": row["question"]
        }
    }

async def recall_semantic_evidence(request):

    try:

        return await asyncio.to_thread(lookup, request)

    except Exception:

        logging.getLogger(__name__).exception(
            "Semantic case memory unavailable; normal routing continues"
        )

        return None

def register_case_semantic_learning(app):

    @app.get("/chat/case-semantic/health")
    def health():

        return {
            "status": "ok",
            "method": "guarded_case_semantic_memory",
            "minimum_similarity": MIN_SIMILARITY,
            "supported_intents": list(PATTERNS)
        }
