
import json
import re
import httpx

from uuid import UUID

FIELDS = (
    "compare_case_id",
    "source_document_id_a",
    "source_document_id_b"
)

def comparison_intent(question):

    return bool(re.search(
        r"\b(?:contradictions?|discrepanc(?:y|ies)|"
        r"inconsistencies|conflicting\s+(?:records|evidence|facts)|"
        r"compare.{0,50}(?:documents?|evidence|records?|parties)|"
        r"matching\s+records)\b",
        question,
        re.I
    ))

def comparison_followup(question):

    return bool(
        re.match(
            r"^(?:what about|and |tell me more|explain more)",
            question.strip(),
            re.I
        )
        and re.search(
            r"invoice|delivery|inspection|defect|trial|"
            r"records?|evidence|more",
            question,
            re.I
        )
    )

def enrich_memory(request, payload):

    for key in FIELDS:

        value = getattr(request, key, None)

        if value is not None:
            payload[key] = str(value)

    if (
        not request.session_id
        or request.mode not in ("auto", "comparison")
        or any(payload.get(key) for key in FIELDS)
    ):
        return

    if not (
        comparison_intent(request.question)
        or comparison_followup(request.question)
        or request.mode == "comparison"
    ):
        return

    from backend.app.services.advanced_chat import database

    with database() as conn:

        row = conn.execute(
            """
            SELECT response_json
            FROM chat_turns
            WHERE session_id=?
            ORDER BY id DESC LIMIT 1
            """,
            (str(request.session_id),)
        ).fetchone()

    if not row:
        return

    previous = json.loads(row["response_json"])

    if previous.get("mode") != "comparison":
        return

    selection = previous.get("comparison_selection") or {}

    if selection.get("case_id_a") != payload.get("case_id"):
        return

    payload["mode"] = "comparison"

    payload["compare_case_id"] = selection.get("case_id_b")

    for key in (
        "source_document_id_a",
        "source_document_id_b"
    ):
        payload[key] = selection.get(key)

async def comparison_reply(app, request):

    q = request.question.strip()

    case = str(request.case_id) if request.case_id else None

    peer = (
        str(request.compare_case_id)
        if request.compare_case_id else None
    )

    source_a = (
        str(request.source_document_id_a)
        if request.source_document_id_a else None
    )

    source_b = (
        str(request.source_document_id_b)
        if request.source_document_id_b else None
    )

    explicit = (
        request.mode == "comparison"
        or bool(peer or source_a or source_b)
    )

    if not explicit:

        if (
            request.mode != "auto"
            or not comparison_intent(q)
            or not case
        ):
            return None

    def result(status, answer, **extra):

        return {
            "mode": "comparison",
            "status": status,
            "question": q,
            "effective_question": q,
            "case_id": case,
            "answer": answer,
            "sections": [],
            **extra
        }

    if request.mode not in ("auto", "comparison"):

        return result(
            "clarification_required",
            "Use comparison mode for cross-document comparison."
        )

    if not case:

        return result(
            "clarification_required",
            "Select your primary case first."
        )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(
            app=app,
            raise_app_exceptions=False
        ),
        base_url="http://internal"
    ) as client:

        if not peer and not source_a and not source_b:

            response = await client.get(
                f"/document-pages/{case}"
            )

            if response.status_code != 200:

                return result(
                    "case_not_found",
                    "Selected case records are unavailable."
                )

            documents = {
                item["source_document_id"]: item.get("filename")
                for item in response.json().get("pages", [])
                if item.get("source_document_id")
            }

            if len(documents) == 2:

                source_a, source_b = list(documents)
                peer = case

            elif len(documents) > 2:

                return result(
                    "clarification_required",
                    "Select two source documents.",
                    candidate_documents=documents
                )

            else:

                response = await client.get("/cases")

                if response.status_code != 200:

                    return result(
                        "clarification_required",
                        "Specify the second case ID."
                    )

                cases = response.json().get("cases", [])

                selected = next(
                    (
                        row for row in cases
                        if str(row.get("case_id")) == case
                    ),
                    None
                )

                def normalized(value):

                    return re.sub(
                        r"\s+", "", str(value or "")
                    ).upper()

                number = normalized(
                    selected.get("case_number")
                    if selected else ""
                )

                candidates = []

                for row in cases:

                    identifier = str(row.get("case_id") or "")

                    if (
                        not number
                        or identifier == case
                        or normalized(row.get("case_number")) != number
                    ):
                        continue

                    try:
                        UUID(identifier)
                    except ValueError:
                        continue

                    candidates.append(identifier)

                candidates = list(dict.fromkeys(candidates))

                if len(candidates) != 1:

                    return result(
                        "clarification_required",
                        "Select the second case ID explicitly.",
                        candidate_case_ids=candidates
                    )

                peer = candidates[0]

        selection = {
            "case_id_a": case,
            "case_id_b": peer or case,
            "source_document_id_a": source_a,
            "source_document_id_b": source_b
        }

        response = await client.post(
            "/compare-evidence",
            json=selection
        )

    if response.status_code != 200:

        return result(
            "unavailable",
            f"Evidence comparison returned HTTP "
            f"{response.status_code}. Check your document selection."
        )

    audit = response.json()

    if audit.get("status") != "compared":

        return result(
            audit.get("status", "insufficient_evidence"),
            audit.get("message") or "No comparable fields found.",
            comparison_selection=selection,
            comparison=audit
        )

    findings = audit["findings"]

    identifiers = set(
        re.findall(
            r"\b[A-Z]{1,12}-\d+[A-Z]?\b",
            q.upper()
        )
    )

    if identifiers:

        findings = [
            item for item in findings
            if item["record_id"] in identifiers
        ]

    else:

        fields = set()

        for pattern, field in [
            (r"invoice", "invoice_amount"),
            (r"delivery", "delivery_date"),
            (r"inspection|defects?", "unresolved_defects"),
            (r"trial|cartons", "one_hour_trial_cartons")
        ]:

            if re.search(pattern, q, re.I):
                fields.add(field)

        if fields:

            findings = [
                item for item in findings
                if item["field"] in fields
            ]

    if re.search(r"\bmatching records\b", q, re.I):

        findings = [
            item for item in findings
            if item["finding_type"] == "matching_recorded_values"
        ]

    lines = [
        f"Evidence comparison for {audit['case_number']}",
        f"Overall: {audit['potential_discrepancies']} "
        f"potential discrepancies and "
        f"{audit['matching_records']} matching records."
    ]

    for finding in findings:

        lines.append(
            f"### {finding['record_id']} - "
            f"{finding['finding_type'].replace('_', ' ')}"
        )

        for side in ("document_a", "document_b"):

            for claim in finding[side]:

                src = claim["source"]

                lines.append(
                    f"- {side.replace('_', ' ').title()}: "
                    f"{claim['value']} [{src['citation_id']}]\n"
                    f"Source: {src['filename']}, "
                    f"{src['source_reference']}\n"
                    f"Evidence: {src['text']}"
                )

    if not findings:

        lines.append(
            "No supported finding matched the requested field."
        )

    lines.append(audit["limitation"])

    return result(
        "ok" if findings else "not_found",
        "\n\n".join(lines),
        comparison_selection=selection,
        comparison=audit,
        displayed_findings=findings
    )
