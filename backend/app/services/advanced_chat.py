

import json

import os

import re

import sqlite3



from pathlib import Path

from uuid import UUID, uuid4

from contextlib import contextmanager

from datetime import datetime, timezone



import httpx



from fastapi import HTTPException

from pydantic import BaseModel, Field

from typing import Literal



from backend.app.services.source_reliability import record_text

from backend.app.services.document_recovery import cite





# --------------------------------------------------

# SOURCE-BACKED FINANCIAL QUESTIONS

# --------------------------------------------------



MONEY = (

    r"(?P<amount>(?:INR|Rs\.?|\u20b9)"

    r"\s*\d+(?:,\d+)*(?:\.\d{1,2})?)"

)



PREFIX = r"\s*[:=]?\s*(?:(?:is|was|of)\s+)?"



PATTERNS = {

    "contract": (

        r"\b(?:total\s+)?contract\s+(?:value|price)"

        + PREFIX + MONEY

    ),

    "paid": (

        r"\b(?:total\s+)?(?:verified|recorded)\s+payments"

        + PREFIX + MONEY

    ),

    "balance": (

        r"\bcontractual\s+balance"

        + PREFIX + MONEY

    )

}



LABELS = {

    "contract": "Recorded contract value",

    "paid": "Recorded total payments",

    "balance": "Recorded contractual balance"

}





def finance_kind(question):



    q = question.lower().strip()



    if re.search(r"\binvoices?\b|\binv-\d+\b", q):

        if re.match(

            r"^(explain|describe|summarize|summarise|"

            r"what|show|tell|list)",

            q

        ):

            return "invoice"



    if re.search(r"\bcontract (?:value|price)\b", q):

        return "contract"



    if re.fullmatch(

        r"(?:what is the )?total (?:verified )?payments\??",

        q

    ):

        return "paid"



    if re.fullmatch(

        r"how much (?:money )?(?:has already been paid|"

        r"has been paid|did they pay|was paid)\??",

        q

    ):

        return "paid"



    if re.fullmatch(

        r"(?:what is the )?(?:remaining |contractual |"

        r"outstanding )balance\??",

        q

    ):

        return "balance"



    return None





def finance_answer(question, records, document_id):



    kind = finance_kind(question)



    if not kind:

        return None



    sources = []

    answers = []

    values = set()



    if kind == "invoice":



        ranked = []



        for record in records:



            body = " ".join(record_text(record).split())

            lower = body.lower()



            if "invoice" not in lower:

                continue



            if not re.search(MONEY, body, re.I):

                continue



            score = sum(

                word in lower

                for word in [

                    "payment", "ledger", "instalment",

                    "disputed", "proposal", "reconciliation"

                ]

            )



            ranked.append((score, record, body))



        ranked.sort(key=lambda row: row[0], reverse=True)



        answers.append(

            "Invoice and payment evidence from the selected "

            "case records. An invoice is not itself proof "

            "of an additional payment."

        )



        for score, record, body in ranked[:4]:



            excerpt = body[:4000]



            if len(body) > 4000:

                excerpt += " [Excerpt shortened]"



            item = cite(record, excerpt, len(sources) + 1)

            sources.append(item)



            answers.append(

                f"[{item['citation_id']}] "

                f"{item['filename']} | "

                f"{item['source_reference']}\n\n"

                f"{excerpt}"

            )



    else:



        seen = set()



        for record in records:



            body = " ".join(record_text(record).split())



            for match in re.finditer(

                PATTERNS[kind], body, re.I

            ):



                amount = match.group("amount")

                values.add(re.sub(r"\D", "", amount))



                key = (

                    record.get("filename"),

                    record.get("page_number"),

                    amount

                )



                if key in seen:

                    continue



                seen.add(key)



                item = cite(

                    record,

                    match.group(0),

                    len(sources) + 1

                )



                sources.append(item)



                answers.append(

                    f"{LABELS[kind]}: {amount} "

                    f"[{item['citation_id']}]\n"

                    f"Source: {item['filename']}, "

                    f"{item['source_reference']}"

                )



    if not sources:

        answers.append(

            "No sufficiently explicit financial record "

            "was identified. Verify the original documents."

        )



    if len(values) > 1:

        answers.insert(

            0,

            "Multiple amounts were recorded. Do not assume "

            "they are equivalent or establish liability."

        )



    answers.append(

        "These are document-reported figures, not independently "

        "verified transactions or judicial findings."

    )



    return {

        "document_id": document_id,

        "question": question,

        "mode": "source_backed_finance",

        "status": "retrieved" if sources else "not_found",

        "answer": "\n\n".join(answers),

        "sources": sources

    }





# --------------------------------------------------

# PERSISTENT CONVERSATION MEMORY

# --------------------------------------------------



DB = (

    Path(os.environ.get("LOCALAPPDATA", str(Path.home())))

    / "JurisChron_AI"

    / "chat_sessions.db"

)





def now():

    return datetime.now(timezone.utc).isoformat()





@contextmanager

def database():



    DB.parent.mkdir(parents=True, exist_ok=True)



    conn = sqlite3.connect(DB, timeout=15)

    conn.row_factory = sqlite3.Row



    try:



        conn.execute("PRAGMA foreign_keys=ON")



        conn.executescript("""

            CREATE TABLE IF NOT EXISTS chat_sessions (

                id TEXT PRIMARY KEY,

                case_id TEXT,

                created_at TEXT NOT NULL

            );



            CREATE TABLE IF NOT EXISTS chat_turns (

                id INTEGER PRIMARY KEY AUTOINCREMENT,

                session_id TEXT NOT NULL,

                question TEXT NOT NULL,

                context_question TEXT NOT NULL,

                response_json TEXT NOT NULL,

                created_at TEXT NOT NULL,

                FOREIGN KEY(session_id)

                    REFERENCES chat_sessions(id)

                    ON DELETE CASCADE

            );



            CREATE INDEX IF NOT EXISTS chat_turns_session

            ON chat_turns(session_id, id);

        """)



        with conn:

            yield conn



    finally:

        conn.close()





class MemoryRequest(BaseModel):



    input_language: str = "auto"
    language: str = "auto"
    question: str = Field(min_length=1, max_length=4000)



    session_id: UUID | None = None

    case_id: UUID | None = None



    compare_case_id: UUID | None = None
    source_document_id_a: UUID | None = None
    source_document_id_b: UUID | None = None
    mode: Literal['auto', 'document', 'law', 'judgments', 'evidence', 'scenario', 'case_research', 'comparison'] = "auto"





def register_conversation_memory(app):



    # JC_V3_MEMORY
    from backend.app.services.intelligence_v3 import memory_scope
    @app.post("/chat/memory")

    @memory_scope
    async def memory_chat(request: MemoryRequest):



        from backend.app.services.intelligence_v3 import prepare_question, finalize
        question = request.question.strip()



        if not question:

            raise HTTPException(400, "Question is required.")



        sid = str(request.session_id or uuid4())

        case = str(request.case_id) if request.case_id else None



        with database() as conn:



            session = conn.execute(

                "SELECT * FROM chat_sessions WHERE id=?",

                (sid,)

            ).fetchone()



            if request.session_id and not session:

                raise HTTPException(404, "Session not found.")



            if session:



                if case and case != session["case_id"]:

                    raise HTTPException(

                        409,

                        "Use a new conversation for a different case."

                    )



                case = session["case_id"]



            else:



                conn.execute(

                    "INSERT INTO chat_sessions VALUES (?, ?, ?)",

                    (sid, case, now())

                )



            previous = conn.execute(

                """

                SELECT id, context_question

                FROM chat_turns

                WHERE session_id=?

                ORDER BY id DESC LIMIT 1

                """,

                (sid,)

            ).fetchone()



        previous_id = previous["id"] if previous else None



        payload = {

            "question": question,

            "case_id": case,

            "mode": request.mode

        }



        if previous:

            payload["previous_question"] = previous[

                "context_question"

            ]



        _jc_english, _jc_language = await prepare_question(question, request, case_id=payload.get("case_id"), previous_question=payload.get("previous_question"))
        payload["question"] = _jc_english
        async with httpx.AsyncClient(

            transport=httpx.ASGITransport(

                app=app,

                raise_app_exceptions=False

            ),

            base_url="http://internal"

        ) as client:



            from backend.app.services.comparison_chat import enrich_memory
            enrich_memory(request, payload)
            # JURISCHRON_INTENT_REPAIR
            from backend.app.services.intent_repair import route_special
            import asyncio as _intent_asyncio
            _prior = None
            if previous_id is not None:
                with database() as _db:
                    _row = _db.execute("SELECT response_json FROM chat_turns WHERE session_id=? AND id=?", (sid, previous_id)).fetchone()
                if _row:
                    _prior = json.loads(_row[0])
            _special = await _intent_asyncio.to_thread(route_special, payload, _prior)
            if _special is None:
                response = await client.post("/chat", json=payload)
            else:
                response = httpx.Response(200, json=_special)



        if response.status_code != 200:

            raise HTTPException(

                response.status_code,

                "Chat processing failed."

            )



        result = response.json()
        result = await finalize(result, question, _jc_english, _jc_language)



        context_question = str(

            result.get("effective_question") or question

        )



        if len(context_question) > 4000:

            context_question = question



        result["session_id"] = sid

        result["retained_case_id"] = case



        with database() as conn:



            conn.execute("BEGIN IMMEDIATE")



            session_exists = conn.execute(

                "SELECT 1 FROM chat_sessions WHERE id=?",

                (sid,)

            ).fetchone()



            if not session_exists:

                raise HTTPException(409, "Session was deleted.")



            current_id = conn.execute(

                "SELECT MAX(id) FROM chat_turns WHERE session_id=?",

                (sid,)

            ).fetchone()[0]



            if current_id != previous_id:

                raise HTTPException(

                    409,

                    "Another message changed this session. Retry."

                )



            conn.execute(

                """

                INSERT INTO chat_turns (

                    session_id, question, context_question,

                    response_json, created_at

                ) VALUES (?, ?, ?, ?, ?)

                """,

                (

                    sid, question, context_question,

                    json.dumps(result, ensure_ascii=False),

                    now()

                )

            )



        return result





    @app.get("/chat/memory/{session_id}")



    def history(session_id: UUID):



        sid = str(session_id)



        with database() as conn:



            session = conn.execute(

                "SELECT * FROM chat_sessions WHERE id=?",

                (sid,)

            ).fetchone()



            if not session:

                raise HTTPException(404, "Session not found.")



            rows = conn.execute(

                """

                SELECT question, response_json, created_at

                FROM chat_turns

                WHERE session_id=?

                ORDER BY id DESC LIMIT 100

                """,

                (sid,)

            ).fetchall()



        return {

            "session_id": sid,

            "case_id": session["case_id"],

            "messages": [

                {

                    "question": row["question"],

                    "response": json.loads(row["response_json"]),

                    "created_at": row["created_at"]

                }

                for row in reversed(rows)

            ]

        }





    @app.delete("/chat/memory/{session_id}")



    def delete_history(session_id: UUID):



        with database() as conn:



            cursor = conn.execute(

                "DELETE FROM chat_sessions WHERE id=?",

                (str(session_id),)

            )



            if not cursor.rowcount:

                raise HTTPException(404, "Session not found.")



        return {"status": "deleted"}

