
import re

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.app.services.source_reliability import (
    compact, record_text, reference, location
)

IPC_URL = "https://www.indiacode.nic.in/bitstream/123456789/4219/1/THE-INDIAN-PENAL-CODE-1860.pdf"

BNS_URL = "https://www.indiacode.nic.in/bitstream/123456789/20062/1/a2023-45.pdf"

BNSS_URL = "https://www.indiacode.nic.in/bitstream/123456789/21544/1/the_bharatiya_nagarik_suraksha_sanhita%2C_2023.pdf"

CRPC_URL = "https://www.indiacode.nic.in/handle/123456789/15247?sam_handle=&view_type=browse"

CONTRACT_URL = "https://www.indiacode.nic.in/bitstream/123456789/2187/2/A187209.pdf"

ACTS = {
    "IPC": "Indian Penal Code, 1860",
    "BNS": "Bharatiya Nyaya Sanhita, 2023",
    "CRPC": "Code of Criminal Procedure, 1973",
    "BNSS": "Bharatiya Nagarik Suraksha Sanhita, 2023",
    "BSA": "Bharatiya Sakshya Adhiniyam, 2023",
    "CONTRACT": "Indian Contract Act, 1872"
}

LAW = {
    ("IPC", "203"): (
        "False information about a committed offence",
        "Covers a person who knows or has reason to believe an offence occurred and supplies information about it that the person knows or believes is false. Maximum imprisonment: two years, or a fine, or both.",
        IPC_URL
    ),

    ("BNS", "240"): (
        "False information about a committed offence",
        "Covers knowingly supplying information believed false about an offence known or reasonably believed to have occurred. Maximum imprisonment: two years, or a fine, or both.",
        BNS_URL
    ),

    ("BNS", "203"): (
        "Prohibited purchase or bidding by a public servant",
        "Concerns a public servant who buys or bids for property despite a legal restriction on doing so. Maximum simple imprisonment: two years, or a fine, or both. Purchased property is subject to confiscation.",
        BNS_URL
    ),

    ("IPC", "420"): (
        "Cheating involving dishonest inducement",
        "Covers cheating that dishonestly induces delivery of property or specified actions involving valuable security. Maximum imprisonment: seven years, plus liability to a fine.",
        IPC_URL
    ),

    ("BNS", "318"): (
        "Cheating",
        "Defines cheating in subsection (1), including deception that induces specified conduct involving property or causes or is likely to cause harm. Different subsections address different circumstances and penalties.",
        BNS_URL
    ),

    ("BNS", "318(4)"): (
        "Cheating involving dishonest inducement",
        "Addresses cheating resulting in dishonest inducement to deliver property or take specified actions involving valuable security. Maximum imprisonment: seven years, plus liability to a fine.",
        BNS_URL
    ),

    ("CRPC", "154"): (
        "Recording information about cognizable offences",
        "Provides the earlier criminal procedure framework for recording information about a cognizable offence at a police station, commonly called an FIR.",
        CRPC_URL
    ),

    ("BNSS", "173"): (
        "Recording information about cognizable offences",
        "Provides for reporting a cognizable offence to the officer in charge of a police station regardless of the area of occurrence. Information may be given orally or electronically, subject to the requirements of the section.",
        BNSS_URL
    ),

    ("CONTRACT", "73"): (
        "Compensation for contractual breach",
        "Addresses compensation for loss naturally resulting from a contractual breach or foreseeable to the parties when contracting. Remote and indirect loss is excluded; available steps to reduce loss must be considered.",
        CONTRACT_URL
    ),

    ("CONTRACT", "74"): (
        "Compensation where a sum or penalty is stipulated",
        "Addresses reasonable compensation generally capped by the sum or penalty named in a contract, subject to statutory exceptions. The maximum is not automatically recoverable.",
        CONTRACT_URL
    )
}

COUNTERPART = {
    ("IPC", "203"): ("BNS", "240"),
    ("BNS", "240"): ("IPC", "203"),
    ("IPC", "420"): ("BNS", "318(4)"),
    ("BNS", "318(4)"): ("IPC", "420"),
    ("CRPC", "154"): ("BNSS", "173"),
    ("BNSS", "173"): ("CRPC", "154")
}

ALIASES = {
    "IPC": r"\b(?:ipc|indian penal code)\b",
    "BNS": r"\b(?:bns|bharatiya nyaya sanhita)\b",
    "CRPC": r"\b(?:crpc|cr\.p\.c\.?|code of criminal procedure)\b",
    "BNSS": r"\b(?:bnss|bharatiya nagarik(?:a)? suraksha sanhita)\b",
    "BSA": r"\b(?:bsa|bharatiya sakshya adhiniyam)\b",
    "CONTRACT": r"\b(?:indian contract act|contract act)\b"
}

NUM = r"\d{1,3}[a-z]?(?:\s*\(\s*\d+\s*\))?"

DATE_NOTE = (
    "BNS and BNSS generally commence on 1 July 2024. "
    "Repeal and savings provisions and any commencement exceptions "
    "matter for earlier matters. Verify the relevant date and applicable law."
)

COMMENCEMENT_SOURCE = "https://www.mha.gov.in/MHA1/Par2017/pdfs/par2024-pdfs/LS10122024/2401.pdf"

def normalized_number(value):
    return re.sub(r"\s+", "", value).upper()

def legal_lookup(question):

    q = question.casefold()

    acts = [
        act for act, pattern in ALIASES.items()
        if re.search(pattern, q)
    ]

    pairs = []

    for act, pattern in ALIASES.items():

        forward = (
            pattern
            + r"\s*(?:,?\s*(?:1860|1872|1973|2023)\s*,?\s*)?"
            + r"(?:(?:section|sec\.?|s\.)\s*)?("
            + NUM
            + r")(?![a-z0-9])"
        )

        reverse = (
            r"\b(?:section|sec\.?)\s*("
            + NUM
            + r")\s*(?:of\s+(?:the\s+)?)?"
            + pattern
        )

        for match in re.finditer(forward, q):
            pairs.append((act, normalized_number(match.group(1))))

        for match in re.finditer(reverse, q):
            pairs.append((act, normalized_number(match.group(1))))

    if not pairs and len(acts) == 1:
        numbers = re.findall(
            r"\b(?:section|sec\.?)\s*(" + NUM + ")",
            q
        )

        pairs.extend(
            (acts[0], normalized_number(n))
            for n in numbers
        )

    if not pairs and re.search(
        r"\bfir\b|first information report", q
    ):
        pairs.extend([
            ("BNSS", "173"),
            ("CRPC", "154")
        ])

    pairs = list(dict.fromkeys(pairs))

    if re.search(
        r"\b(corresponding|equivalent|counterpart|replaced by)\b",
        q
    ):
        pairs = list(dict.fromkeys(
            pairs + [
                COUNTERPART[p]
                for p in pairs
                if p in COUNTERPART
            ]
        ))

    sources = []
    lines = []

    if not pairs:

        if re.search(r"\d+", q):
            return {
                "question": question,
                "mode": "verified_law",
                "status": "clarification_required",
                "answer": (
                    "Specify the Act and section, for example "
                    "IPC Section 203 or BNS Section 203. "
                    "The same section number can refer to different laws."
                ),
                "sources": []
            }

        available = [
            f"{a} {n}"
            for a, n in LAW
            if not acts or a in acts
        ]

        return {
            "question": question,
            "mode": "verified_law",
            "status": "limited_coverage",
            "answer": (
                "Verified starter library only. Available sections: "
                + (", ".join(available) or "None for that Act yet.")
                + ". Ask for a specific Act and section. "
                "No unsupported legal explanation will be generated."
            ),
            "sources": []
        }

    for pair in pairs:

        act, number = pair
        entry = LAW.get(pair)

        if not entry:
            lines.append(
                f"{ACTS[act]} Section {number}: "
                "Not available in the verified starter library. "
                "Consult the official statute; no interpretation generated."
            )
            continue

        title, explanation, url = entry

        sid = f"L{len(sources) + 1}"

        lines.append(
            f"{ACTS[act]} - Section {number}: {title}\n"
            f"{explanation} [{sid}]"
        )

        sources.append({
            "citation_id": sid,
            "act": ACTS[act],
            "section": number,
            "source_url": url,
            "source_reference": f"Section {number}",
            "text": explanation,
            "source_type": "paraphrased government statute"
        })

    lines.append(DATE_NOTE)

    lines.append(
        "Official commencement reference: "
        + COMMENCEMENT_SOURCE
    )

    lines.append(
        "General legal information only. This answer does not "
        "determine which legal provision applies to a particular case."
    )

    lines.append(
        "Coverage is limited to the manually curated verified starter library."
    )

    return {
        "question": question,
        "mode": "verified_law",
        "status": (
            "answered"
            if len(sources) == len(pairs)
            else "limited_coverage"
        ),
        "answer": "\n\n".join(lines),
        "sources": sources
    }

def source_entry(record, quote, sid):

    return {
        "citation_id": sid,
        "filename": record.get("filename"),
        "source_document_id": record.get("source_document_id"),
        "source_reference": location(reference(record)),
        "page_number": record.get("page_number"),
        "paragraph_number": record.get("paragraph_number"),
        "table_number": record.get("table_number"),
        "row_number": record.get("row_number"),
        "text": quote
    }

def excerpts(records):

    for record in records:

        text = compact(record_text(record))

        for phrase in re.split(
            r"(?<=[.!?])\s+(?=[A-Z0-9])",
            text
        ):

            phrase = phrase.strip()

            if 20 <= len(phrase) <= 850:
                yield record, phrase

def case_legal_mentions(question, records):

    provisions = []
    clauses = []
    sources = []
    seen = set()

    for record, quote in excerpts(records):

        patterns = [
            (
                "section",
                r"\b(?:sections?|sec\.?)\s+\d+[A-Za-z]?(?:\s*\(\d+\))*"
            ),
            (
                "clause",
                r"\bclause\s+\d+(?:\.\d+)*"
            )
        ]

        for kind, pattern in patterns:

            for match in re.finditer(pattern, quote, re.I):

                label = match.group()

                key = (
                    label.casefold(),
                    record.get("source_document_id"),
                    location(reference(record))
                )

                if key in seen:
                    continue

                seen.add(key)

                sid = f"S{len(sources) + 1}"

                sources.append(
                    source_entry(record, quote, sid)
                )

                if kind == "section":

                    act = [
                        name
                        for name, p in ALIASES.items()
                        if re.search(p, quote, re.I)
                    ]

                    provisions.append(
                        f"- {label}; statute: "
                        f"{', '.join(act) if act else 'not identified in excerpt'} "
                        f"[{sid}]"
                    )

                else:

                    clauses.append(
                        f"- {label} "
                        f"(contract clause, not a verified statutory provision) "
                        f"[{sid}]"
                    )

    lines = [
        "Explicit legal references in uploaded records "
        "(not an assessment of applicable law)."
    ]

    lines.append(
        "Statutory section-like references:\n"
        + (
            "\n".join(provisions)
            if provisions
            else "No explicit statutory section reference identified in the saved text."
        )
    )

    lines.append(
        "Contract clauses, separate from statutory sections:\n"
        + (
            "\n".join(clauses)
            if clauses
            else "No numbered contract clauses identified."
        )
    )

    lines.append(
        "A reference does not establish liability or that a statute applies. "
        "Consult counsel before applying a criminal or civil provision."
    )

    return {
        "question": question,
        "mode": "case_legal_mentions",
        "answer": "\n\n".join(lines),
        "sources": sources,
        "total_records_analyzed": len(records)
    }

def case_preparation(question, records):

    groups = [
        (
            "High priority - recorded requests or directions",
            r"\b(?:tribunal|court|judge|magistrate|parties)\b.{0,150}\b(?:directed|requested|ordered|identified)\b",
            "Verify the recorded requests and obtain the named records where available. Ask counsel whether any direction remains outstanding."
        ),
        (
            "High priority - recorded gaps or limitations",
            r"\b(?:no (?:common |jointly )?signed|without (?:a |any )?signed|not all been produced|awaiting originals|missing|unsigned|not present|no jointly signed|did not submit)\b",
            "Confirm the scope of each recorded gap. Obtain genuine existing records where available; do not create or backdate evidence."
        ),
        (
            "High priority - disputed records and reconciliation",
            r"\b(?:discrepancy|reconciliation|underlying.*compared|original.*supporting logs|should be checked|disagree|conflicting date)\b",
            "Compare original versions, supporting logs and relevant correspondence. Ask counsel which differences matter."
        ),
        (
            "Review financial and loss evidence",
            r"\b(?:claimed (?:loss|disruption)|disruption (?:claim|costs)|payment reconciliation|verified payments|contractual balance)\b",
            "Check the relevant ledger, transfer records, invoices and documentation of claimed losses. Do not treat a claimed amount as an award."
        ),
        (
            "Verify current proceedings",
            r"\b(?:scheduled hearing|next hearing|claim remains pending|final judgment|latest status|last recorded entry|scheduled event)\b",
            "Check the latest official order or case status with counsel. A historical scheduled hearing is not evidence it occurred."
        )
    ]

    rows = list(excerpts(records))
    sources = []
    sections = []

    for title, pattern, recommendation in groups:

        matches = [
            (record, phrase)
            for record, phrase in rows
            if re.search(pattern, phrase, re.I)
        ]

        matches.reverse()

        if "gaps or limitations" in title:

            matches.sort(
                key=lambda item: -int(bool(re.search(
                    r"no (?:common |jointly )?signed|not all been produced|awaiting originals|did not submit",
                    item[1], re.I
                )))
            )

        elif "disputed records" in title:

            matches.sort(
                key=lambda item: -int(bool(re.search(
                    r"discrepancy|should be checked|needs the original|underlying.*compared|conflicting date",
                    item[1], re.I
                )))
            )

        elif "financial and loss" in title:

            matches.sort(
                key=lambda item: -int(bool(re.search(
                    r"(?:INR|Rs\.?|₹)\s*\d",
                    item[1], re.I
                )))
            )

        chosen = []
        seen = set()

        for record, phrase in matches:

            key = (
                record.get("source_document_id"),
                location(reference(record)),
                phrase.casefold()
            )

            if key in seen:
                continue

            seen.add(key)

            chosen.append((record, phrase))

            if len(chosen) == 4:
                break

        if not chosen:
            continue

        parts = [
            title,
            "Recommended verification: " + recommendation,
            "Supporting passages (document statements, not independent findings):"
        ]

        for record, phrase in chosen:

            sid = f"S{len(sources) + 1}"

            sources.append(
                source_entry(record, phrase, sid)
            )

            parts.append(
                f"- [{sid}] {record.get('filename')} | "
                f"{location(reference(record))}: {phrase}"
            )

        sections.append("\n".join(parts))

    if not sections:
        sections.append(
            "No matching explicit evidence gaps or directions were "
            "identified by this checklist. Manually review the documents "
            "and discuss the actual procedural status with counsel."
        )

    answer = "\n\n".join([
        "Evidence-linked case preparation checklist.",
        f"Reviewed {len(records)} saved source records. "
        "Priority labels and recommendations are suggestions, not court directions."
    ] + sections + [
        "Questions for counsel: Which records are required? "
        "Which allegations remain disputed? Are there later orders "
        "or filing deadlines? Does the evidence establish the relevant "
        "elements of any legal claim?",

        "This is an extractive review aid, not a complete legal opinion. "
        "Absence from uploaded records does not prove a document does not exist. "
        "Original evidence and current case status require verification."
    ])

    return {
        "question": question,
        "mode": "case_preparation",
        "answer": answer,
        "sources": sources,
        "total_records_analyzed": len(records)
    }

def load_records(loader, case_id):

    try:
        return loader(case_id)

    except FileNotFoundError:

        raise HTTPException(
            status_code=404,
            detail="Saved case records not found."
        )

def route_legal_question(question, case_id, loader):

    q = question.casefold()

    if re.search(
        r"(?:lawyer[- ]ready summary|complete case summary|full case summary|summari[sz]e the entire case|complete summary of this case)",
        q
    ):
        return None

    prep = re.search(
        r"what (?:should|can) i do next|what to do next|documents.{0,45}(?:collect|verify)|prepare a checklist|case preparation|discuss with (?:my |a )?lawyer|missing evidence.{0,35}questions",
        q
    )

    law = (
        any(re.search(p, q) for p in ALIASES.values())
        or bool(re.search(
            r"\b(?:legal sections?|statutory (?:sections?|provisions?)|indian law|fir|first information report|civil law|criminal law|civil case|criminal case|legal advice|legal provision)\b|\bsection\s+\d",
            q
        ))
    )

    case_context = bool(re.search(
        r"\b(?:my case|this case|case documents?|uploaded|provided documents?|dossier)\b",
        q
    ))

    if prep:

        result = case_preparation(
            question,
            load_records(loader, case_id)
        )

    elif law and case_context:

        result = case_legal_mentions(
            question,
            load_records(loader, case_id)
        )

    elif law:

        result = legal_lookup(question)

    else:

        return None

    result["document_id"] = case_id

    return result

class LegalAskRequest(BaseModel):
    question: str

def register_legal_assistant(app, loader):

    router = APIRouter(
        tags=["Verified Legal Assistant"]
    )

    @router.post("/legal-ask")
    def general_law_question(request: LegalAskRequest):

        if not request.question.strip():
            raise HTTPException(
                status_code=400,
                detail="Question required."
            )

        return legal_lookup(
            request.question.strip()
        )

    @router.get("/cases/{case_id}/legal-references")
    def legal_references(case_id: str):

        return case_legal_mentions(
            "List explicit legal references.",
            load_records(loader, case_id)
        )

    @router.get("/cases/{case_id}/preparation")
    def preparation(case_id: str):

        return case_preparation(
            "Prepare a case checklist.",
            load_records(loader, case_id)
        )

    app.include_router(router)


# Expanded offline legal library integration.

from backend.app.services import law_index_service as indexed_law

_starter_lookup = legal_lookup
_previous_route = route_legal_question
_previous_register = register_legal_assistant

def legal_lookup(question):
    return indexed_law.indexed_lookup(
        question,
        _starter_lookup
    )

def route_legal_question(question, case_id, loader):

    q = question.casefold()

    result = _previous_route(
        question,
        case_id,
        loader
    )

    if result is not None and result.get("mode") != "case_legal_mentions":
        return result

    if re.search(
        r"lawyer[- ]ready summary|complete case summary|full case summary|summari[sz]e the entire case|complete summary of this case",
        q
    ):
        return result

    pairs, acts, _ = indexed_law.parse(question)

    case_context = bool(re.search(
        r"\b(?:my case|this case|case documents?|uploaded|provided documents?|dossier)\b",
        q
    ))

    if result is None and (
        pairs or acts or re.search(
            r"\b(?:legal provisions?|statutory provisions?|laws?|articles?\s+\d)\b",
            q
        )
    ):

        if case_context:
            result = case_legal_mentions(
                question,
                load_records(loader, case_id)
            )
        else:
            result = legal_lookup(question)

        result["document_id"] = case_id

    if result and result.get("mode") == "case_legal_mentions" and (pairs or acts):

        research = legal_lookup(question)

        result["legal_research"] = research

        if research.get("sources"):
            result["answer"] += (
                "\n\nSeparate statutory research "
                "(not a finding that a provision applies):\n"
                + research["answer"]
            )

    return result

def register_legal_assistant(app, loader):

    _previous_register(app, loader)

    extra = APIRouter(tags=["Local Legal Library"])

    @extra.get("/law-library/health")
    def library_health():
        try:
            return {
                "status": "ok",
                **indexed_law.health()
            }
        except Exception:
            raise HTTPException(
                status_code=503,
                detail="Legal index unavailable"
            )

    app.include_router(extra)


# Grounded legal explanation integration.

from backend.app.services.legal_explainer import register_legal_explainer

_register_before_explainer = register_legal_assistant

def register_legal_assistant(app, loader):
    _register_before_explainer(app, loader)
    register_legal_explainer(app, legal_lookup)


# Evidence recommendation integration.

from backend.app.services.evidence_recommendations import evidence_recommendations

_register_before_evidence = register_legal_assistant
_route_before_evidence = route_legal_question

def register_legal_assistant(app, loader):

    _register_before_evidence(app, loader)

    @app.get(
        "/cases/{case_id}/evidence-recommendations",
        tags=["Case Preparation"]
    )
    def evidence_review(case_id: str):

        records = load_records(loader, case_id)

        return evidence_recommendations(case_id, records)

def route_legal_question(question, case_id, loader):

    if re.search(
        r"\b(?:which|what)\s+(?:supporting\s+)?"
        r"(?:documents?|records?|evidence)\b.{0,80}"
        r"\b(?:collect|obtain|gather|verify)\b|"
        r"\brecommend\s+(?:supporting\s+)?"
        r"(?:documents?|evidence|records)\b",
        question,
        re.I
    ):

        result = evidence_recommendations(
            case_id,
            load_records(loader, case_id)
        )

        result["question"] = question

        return result

    return _route_before_evidence(question, case_id, loader)

