
import re
import asyncio
import logging

from collections import defaultdict

from backend.app.services.case_learning import snapshot

from backend.app.services.source_reliability import (
    record_text,
    reference,
    location
)

LOG = logging.getLogger(__name__)

DATE_HEAD = re.compile(
    r"\b\d{1,2}\s+"
    r"(?:January|February|March|April|May|June|"
    r"July|August|September|October|November|December|"
    r"Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)"
    r"\s+\d{4}\s*:",
    re.I
)

FOOTER = re.compile(
    r"Testing only\s*[-–—]|"
    r"^\s*Page\s+\d+\s+of\s+\d+\s*$",
    re.I | re.M
)

FIN = re.compile(
    r"\b(?:payment|payments|paid|fin-\d+|invoice|"
    r"invoiced|invoicing|transfer|contract value|"
    r"consideration|outstanding|balance|amount received|"
    r"change proposal|change order|charges?)\b",
    re.I
)


def compact(text):

    return " ".join(str(text or "").split())


# ==========================================
# INTELLIGENT CASE QUESTION ROUTING
# ==========================================

def view_for(question):

    q = compact(question).lower().strip(" ?!.")

    # Preserve existing legal tools and PDF actions.

    if re.search(
        r"\b(?:pdf|download|export|compare|comparison|"
        r"legal advice|law|section|article|judgment|"
        r"liability|entitlement|win|should|"
        r"calculate|calculation)\b",
        q
    ):

        return None

    broad_patterns = [

        r"(?:please\s+)?(?:tell me\s+)?"
        r"what (?:has )?happen(?:ed)? "
        r"(?:in|with) (?:this|the|my) "
        r"(?:case|document|matter)",

        r"(?:please\s+)?what (?:is|was) "
        r"(?:this|the|my) (?:case|matter) about",

        r"(?:please\s+)?(?:explain|describe|summari[sz]e) "
        r"(?:this|the|my|selected) "
        r"(?:uploaded |selected |entire |whole )?"
        r"(?:case|document|documents|matter)"
        r"(?: simply| in simple (?:language|words))?",

        r"(?:generate|give me|provide|show)"
        r"(?: a| the)? "
        r"(?:complete |full |brief |short |lawyer-ready )*"
        r"(?:case summary|summary of (?:this|the|my) "
        r"(?:entire |whole )?case)",

        r"(?:tell me about (?:this|the|my) case)",

        r"(?:case overview|case summary|what happened here)"
    ]

    for pattern in broad_patterns:

        if re.fullmatch(pattern, q):
            return "overview"

    # Explicit financial-record questions only.

    if FIN.search(q):

        if re.search(
            r"\b(?:FIN|INV)-\d+\b",
            q,
            re.I
        ):
            return "finance"

        if re.search(
            r"\b(?:payment history|payment dates?|"
            r"payment details|payments made|payments received|"
            r"payments recorded|recorded payments|"
            r"total payments?|amount paid|amount received|"
            r"invoice amount|invoice details|"
            r"list payments|show payments|"
            r"how much was paid)\b",
            q
        ):
            return "finance"

    return None


# ==========================================
# EXTRACT COMPLETE SOURCE BLOCKS
# ==========================================

def blocks(record):

    raw = record_text(record)

    if not raw.strip():
        return []

    footer = FOOTER.search(raw)

    if footer:
        raw = raw[:footer.start()]

    hits = list(DATE_HEAD.finditer(raw))

    output = []

    header = (
        raw[:hits[0].start()]
        if hits
        else raw
    )

    for line in header.splitlines():

        if re.match(
            r"\s*(?:case\s*(?:no\.?|number)\s*:?"
            r"|petitioner\s*:|respondent\s*:|"
            r"appellant\s*:|plaintiff\s*:|defendant\s*:)",
            line,
            re.I
        ):

            output.append((
                "identity",
                compact(line)
            ))

        elif re.search(
            r"respondent-side evidence|petitioner-side dossier",
            line,
            re.I
        ):

            output.append((
                "identity",
                compact(line)
            ))

    if hits:

        for i, match in enumerate(hits):

            end = (
                hits[i + 1].start()
                if i + 1 < len(hits)
                else len(raw)
            )

            passage = compact(
                raw[match.start():end]
            )

            if not passage:
                continue

            heading = (
                raw[match.start():]
                .splitlines()[0][:130]
            )

            if re.search(
                r"\b(?:case position|case status|"
                r"final entry|scheduled hearing|hearing|"
                r"settlement conference|direction|adjournment)\b",
                heading,
                re.I
            ):

                category = "position"

            elif re.search(
                r"\b(?:claim|supplement filed|notice|"
                r"reply|objection|dispute|demand)\b",
                heading,
                re.I
            ):

                category = "claims"

            elif FIN.search(heading):

                category = "finance"

            else:

                category = "events"

            output.append((
                category,
                passage
            ))

    else:

        for paragraph in re.split(
            r"\n\s*\n",
            raw
        ):

            text = compact(paragraph)

            if len(text) >= 60:

                output.append((
                    "finance" if FIN.search(text) else "events",
                    text
                ))

    return output


# ==========================================
# BUILD SOURCE-VERIFIED OVERVIEW
# ==========================================

def overview(records, question, view):

    candidates = defaultdict(list)

    seen = set()

    for record in records:

        raw = compact(record_text(record))

        for kind, quote in blocks(record):

            key = (
                str(record.get("source_document_id")),
                location(reference(record)),
                quote
            )

            if (
                key in seen
                or not quote
                or quote not in raw
                or len(quote) > 2500
            ):
                continue

            seen.add(key)

            candidates[kind].append((
                record,
                quote
            ))

    titles = {
        "identity": "Case identification",
        "finance": "Invoice and payment records",
        "events": "Delivery, inspection and other events",
        "claims": "Claims and disputed issues",
        "position": "Recorded procedural position"
    }

    limits = {
        "identity": 6,
        "finance": 4,
        "events": 5,
        "claims": 3,
        "position": 2
    }

    ids = set(re.findall(
        r"\b(?:FIN|INV)-\d+\b",
        question.upper()
    ))

    if view == "finance":

        matched = []

        for kind in (
            "finance",
            "events",
            "claims",
            "position"
        ):

            for record, quote in candidates[kind]:

                quote_ids = set(re.findall(
                    r"\b(?:FIN|INV)-\d+\b",
                    quote.upper()
                ))

                if (
                    (ids and ids.intersection(quote_ids))
                    or (not ids and FIN.search(quote))
                ):

                    matched.append((
                        record,
                        quote
                    ))

        candidates = {
            "finance": matched
        }

        limits = {
            "finance": 6
        }

    filenames = list(dict.fromkeys(
        str(r.get("filename") or "Unnamed source")
        for r in records
    ))

    answer = [

        (
            "## What the selected records say"
            if view == "overview"
            else "## Source-linked financial records"
        ),

        "The following passages come from the selected "
        "uploaded records. Party statements are their "
        "reported versions, not independent court findings.",

        "**Selected files:** " + ", ".join(filenames)
    ]

    sources = []

    matched_count = sum(
        len(items)
        for items in candidates.values()
    )

    for kind in (
        "identity",
        "finance",
        "events",
        "claims",
        "position"
    ):

        items = candidates.get(kind, [])

        if not items:
            continue

        if kind == "position":
            items = items[-limits[kind]:]
        else:
            items = items[:limits[kind]]

        answer.append("### " + titles[kind])

        for record, quote in items:

            cid = "S" + str(len(sources) + 1)

            sources.append({
                "citation_id": cid,
                "filename": record.get("filename"),
                "source_document_id": record.get(
                    "source_document_id"
                ),
                "page_number": record.get("page_number"),
                "source_reference": location(reference(record)),
                "text": quote
            })

            answer.append(
                f"- {quote} [{cid}]"
            )

    if not sources:

        answer.append(
            "No matching complete passage was identified. "
            "Check the selected documents or ask "
            "a more specific question."
        )

    if len(sources) < matched_count:

        answer.append(
            f"Selected {len(sources)} of "
            f"{matched_count} matched passages. "
            "Additional details may remain in the files."
        )

    if view == "finance":

        answer.append(
            "Payment totals, individual transfers and "
            "disputed invoices are separate. "
            "No missing payment date, total or "
            "entitlement has been inferred."
        )

    else:

        answer.append(
            "A scheduled hearing is not proof that it "
            "occurred or that any decision was made. "
            "Current case status is not independently established."
        )

    return {

        "mode": "document",

        "action": (
            "case_record_overview"
            if view == "overview"
            else "source_financial_records"
        ),

        "status": (
            "retrieved" if sources else "not_found"
        ),

        "answer": "\n\n".join(answer),

        "sections": [],

        "sources": sources,

        "verification": {
            "status": (
                "source_passages_matched"
                if sources else "no_match"
            ),
            "matched_passages": len(sources),
            "scope": (
                "Normalized source passage match only; "
                "not independent factual or legal authentication."
            )
        }
    }


# ==========================================
# SELECTED CASE SECURITY AND ROUTING
# ==========================================

async def safe_case_answer(request):

    case_id = getattr(
        request,
        "case_id",
        None
    )

    question = str(
        getattr(request, "question", "") or ""
    )

    mode = str(
        getattr(request, "mode", "auto") or "auto"
    )

    view = view_for(question)

    if (
        not case_id
        or not view
        or mode not in ("auto", "document")
    ):

        return None

    if any(
        getattr(request, key, None)
        for key in (
            "compare_case_id",
            "source_document_id_a",
            "source_document_id_b"
        )
    ):

        return None

    try:

        records, digest = await asyncio.to_thread(
            snapshot,
            str(case_id)
        )

        selected_doc = getattr(
            request,
            "source_document_id",
            None
        )

        if selected_doc:

            records = [
                record for record in records
                if str(record.get("source_document_id"))
                == str(selected_doc)
            ]

        if not records:
            raise ValueError("No selected records")

        result = await asyncio.to_thread(
            overview,
            records,
            question,
            view
        )

        current = await asyncio.to_thread(
            snapshot,
            str(case_id)
        )

        if current[1] != digest:
            raise ValueError(
                "Source records changed during retrieval"
            )

        result["effective_question"] = question

        return result

    except Exception:

        LOG.exception("Selected case overview failed")

        return {
            "mode": "document",
            "action": "case_record_overview",
            "status": "unavailable",
            "answer": (
                "The selected case records could not be "
                "read reliably. Check the uploaded documents "
                "and try again."
            ),
            "sections": [],
            "sources": []
        }



# JC_NUMBERED_CASE_QUESTIONS_V1

_jc_single_case_answer = safe_case_answer
_jc_original_view = view_for


def view_for(question):

    q = compact(question).strip(" ?!.")

    if re.fullmatch(
        r"(?:what is|what was|tell me) (?:the )?(?:total )?"
        r"amount (?:of|on|for) (?:invoice )?INV-\d+",
        q,
        re.I
    ):
        return "finance"

    return _jc_original_view(question)


def jc_numbered_questions(question):

    text = str(question or "").strip()

    markers = list(re.finditer(
        r"(?m)(?:^[ \t]*|(?<=[?.!])\s+)(\d{1,2})\\?[.)][ \t]+",
        text
    ))

    if not markers or markers[0].start() != 0:
        return []

    if not 2 <= len(markers) <= 8:
        return []

    if [int(m.group(1)) for m in markers] != list(
        range(1, len(markers) + 1)
    ):
        return []

    parts = [
        text[
            m.end():
            markers[i + 1].start()
            if i + 1 < len(markers)
            else len(text)
        ].strip()
        for i, m in enumerate(markers)
    ]

    return parts if all(parts) else []


async def safe_case_answer(request):

    parts = jc_numbered_questions(
        getattr(request, "question", "")
    )

    if (
        not parts
        or not getattr(request, "case_id", None)
        or getattr(request, "mode", "auto")
            not in (None, "auto", "document")
        or any(
            getattr(request, k, None)
            for k in (
                "compare_case_id",
                "source_document_id_a",
                "source_document_id_b"
            )
        )
        or not any(view_for(p) for p in parts)
    ):

        return await _jc_single_case_answer(request)

    sources = []
    keys = {}
    lines = ["## Answers to your questions"]

    completed = 0
    overview_index = None

    try:

        records, digest = await asyncio.to_thread(
            snapshot, str(request.case_id)
        )

        doc = getattr(request, "source_document_id", None)

        if doc:
            records = [
                r for r in records
                if str(r.get("source_document_id")) == str(doc)
            ]

        if not records:
            raise ValueError("No selected records")

        for i, q in enumerate(parts, 1):

            lines.append(f"### {i}. {q}")

            view = view_for(q)

            if not view:

                lines.append(
                    "Please ask this question separately. "
                    "It requires a different research or chat mode."
                )

                continue

            if view == "overview" and overview_index is not None:

                lines.append(
                    f"See answer {overview_index} for the explanation "
                    "of the same selected records."
                )

                completed += 1

                continue

            result = await asyncio.to_thread(
                overview, records, q, view
            )

            if not result.get("sources"):

                lines.append(
                    "No matching complete passage was found "
                    "in the selected records."
                )

                continue

            mapping = {}

            for item in result["sources"]:

                key = tuple(
                    str(item.get(k, ""))
                    for k in (
                        "source_document_id",
                        "filename",
                        "source_reference",
                        "page_number",
                        "text"
                    )
                )

                if key not in keys:

                    sid = "S" + str(len(sources) + 1)

                    keys[key] = sid

                    sources.append(
                        dict(item, citation_id=sid)
                    )

                mapping[item["citation_id"]] = keys[key]

            answer = str(result["answer"])

            answer = re.sub(
                r"^## [^\n]+\n+",
                "",
                answer,
                count=1
            )

            answer = re.sub(
                r"(?m)^### ",
                "#### ",
                answer
            )

            answer = re.sub(
                r"\[(S\d+)\]",
                lambda m: "[" + mapping.get(
                    m.group(1), m.group(1)
                ) + "]",
                answer
            )

            lines.append(answer)

            if re.search(r"\bwhen\b.*\bFIN-\d+\b", q, re.I):

                lines.append(
                    "A reconciliation date is not necessarily "
                    "the original bank-transfer date."
                )

            if view == "overview":
                overview_index = i

            completed += 1

        current_digest = (
            await asyncio.to_thread(
                snapshot, str(request.case_id)
            )
        )[1]

        if current_digest != digest:
            raise ValueError("Records changed during the answer")

        return {
            "mode": "document",
            "action": "multi_question_case_answer",
            "status": (
                "retrieved"
                if completed == len(parts)
                else "partial"
                if completed
                else "not_found"
            ),
            "answer": "\n\n".join(lines),
            "sections": [],
            "sources": sources,
            "question_count": len(parts),
            "answered_count": completed,
            "verification": {
                "status": (
                    "source_passages_matched"
                    if sources else "no_match"
                ),
                "scope": (
                    "Matched source passages; "
                    "not independent factual verification."
                )
            }
        }

    except Exception:

        return {
            "mode": "document",
            "action": "multi_question_case_answer",
            "status": "unavailable",
            "answer": (
                "The selected records could not be read reliably. "
                "Retry or check the uploaded files."
            ),
            "sections": [],
            "sources": []
        }



# JC_CONTEXT_FOLLOWUP_V1

from copy import copy as _jc_copy_request

_jc_previous_safe_answer = safe_case_answer

def jc_context_question(request):

    q = compact(
        getattr(request, "question", "")
    ).lower().strip(" ?!.")

    if not re.fullmatch(
        r"(?:what is (?:this|that)|"
        r"what does (?:this|that) mean|"
        r"explain (?:this|that)|"
        r"tell me more about (?:this|that))",
        q
    ):
        return None

    if not getattr(request, "case_id", None):
        return None

    if (getattr(request, "mode", None) or "auto") not in (
        "auto", "document"
    ):
        return None

    if any(
        getattr(request, k, None)
        for k in (
            "compare_case_id",
            "source_document_id_a",
            "source_document_id_b"
        )
    ):
        return None

    previous = str(
        getattr(request, "previous_question", "") or ""
    ).strip()

    if previous:

        parts = jc_numbered_questions(previous)

        if parts:

            if not all(view_for(p) for p in parts):
                return None

        elif view_for(previous) == "finance":

            return previous

        elif view_for(previous) != "overview":

            return None

    return "Explain this document"

async def safe_case_answer(request):

    question = jc_context_question(request)

    if question is None:
        return await _jc_previous_safe_answer(request)

    if callable(getattr(request, "model_copy", None)):

        scoped = request.model_copy(
            update={"question": question}
        )

    else:

        scoped = _jc_copy_request(request)
        scoped.question = question

    result = await _jc_previous_safe_answer(scoped)

    if result and result.get("status") == "retrieved":

        result = dict(result)

        result["answer"] = (
            "Assuming you mean the selected case records:\n\n"
            + result["answer"]
        )

        result["effective_question"] = question

    return result



# JC_FOLLOWUP_REFINEMENT_V1

_jc_before_refinement = safe_case_answer
_jc_view_before_refinement = view_for


def jc_clean_single_number(question):

    text = str(question or "").strip()

    markers = list(re.finditer(
        r"(?m)(?:^[ \t]*|(?<=[?.!])\s+)\d{1,2}\\?[.)][ \t]+",
        text
    ))

    if len(markers) == 1 and markers[0].start() == 0:
        return text[markers[0].end():].strip()

    return text


def view_for(question):

    return _jc_view_before_refinement(
        jc_clean_single_number(question)
    )


def jc_request_with_question(request, question):

    if callable(getattr(request, "model_copy", None)):

        return request.model_copy(
            update={"question": question}
        )

    copied = _jc_copy_request(request)
    copied.question = question

    return copied


def jc_record_ids(text):

    return set(re.findall(
        r"\b(?:FIN|INV)-\d+\b",
        str(text).upper()
    ))


async def safe_case_answer(request):

    q = jc_clean_single_number(
        getattr(request, "question", "")
    )

    scoped = jc_request_with_question(request, q)

    context = jc_context_question(scoped)

    if not context or view_for(context) != "finance":

        return await _jc_before_refinement(scoped)

    ids = jc_record_ids(context)

    if len(ids) != 1:

        return await _jc_before_refinement(scoped)

    anchor = next(iter(ids))

    try:

        records, digest = await asyncio.to_thread(
            snapshot, str(scoped.case_id)
        )

        doc = getattr(scoped, "source_document_id", None)

        if doc:

            records = [
                r for r in records
                if str(r.get("source_document_id")) == str(doc)
            ]

        if not records:
            raise ValueError("No selected records")

        original = await asyncio.to_thread(
            overview, records, context, "finance"
        )

        base_sources = [
            s for s in original.get("sources", [])
            if anchor in jc_record_ids(s.get("text", ""))
        ]

        if not base_sources:
            return await _jc_before_refinement(scoped)

        related = set()

        for s in base_sources:
            related.update(
                jc_record_ids(s.get("text", ""))
            )

        related.discard(anchor)

        prefix = (
            "INV-" if anchor.startswith("FIN-") else "FIN-"
        )

        related = sorted(
            i for i in related if i.startswith(prefix)
        )

        sources = []
        seen = set()

        lines = [
            f"## Understanding {anchor}",
            "Assuming you mean the financial record "
            "in our previous discussion.",
            "### What the selected records say"
        ]

        def add(source):

            key = tuple(
                str(source.get(k, ""))
                for k in (
                    "source_document_id",
                    "filename",
                    "source_reference",
                    "page_number",
                    "text"
                )
            )

            if key in seen:
                return False

            seen.add(key)

            sid = "S" + str(len(sources) + 1)

            item = dict(source, citation_id=sid)

            sources.append(item)

            lines.append(f"- {item['text']} [{sid}]")

            return True

        for s in base_sources:
            add(s)

        lines.append("### Why this record matters")

        if anchor.startswith("FIN-"):

            lines.append(
                "This is a payment reference in the selected "
                "records. A dated reconciliation entry does "
                "not by itself establish the original transfer date."
            )

        else:

            lines.append(
                "This is an invoice reference in the selected "
                "records. An invoiced amount is not automatically "
                "an admitted debt."
            )

        lines.append(
            "An invoice total, payments received, a disputed "
            "balance and a separate claim for losses are "
            "different figures."
        )

        definition = q.lower().strip(" ?!.") in (
            "what is this",
            "what is that"
        )

        if not definition:

            lines.append("### Related financial evidence")

            count = 0

            for rid in related[:4]:

                result = await asyncio.to_thread(
                    overview,
                    records,
                    "Explain " + rid,
                    "finance"
                )

                for s in result.get("sources", []):

                    quote = s.get("text", "")

                    if rid not in jc_record_ids(quote):
                        continue

                    if not re.search(
                        r"\b(?:invoice|payment|transfer|reconciled)\b",
                        quote,
                        re.I
                    ):
                        continue

                    if re.search(
                        r"^.{0,45}:\s*(?:case position|case status|hearing)\b",
                        quote,
                        re.I
                    ):
                        continue

                    if add(s):
                        count += 1

                    if count >= 4:
                        break

                if count >= 4:
                    break

            if not count:

                lines.append(
                    "No additional linked financial passage "
                    "was identified in the selected records."
                )

        current_digest = (
            await asyncio.to_thread(
                snapshot, str(scoped.case_id)
            )
        )[1]

        if current_digest != digest:
            raise ValueError("Selected records changed")

        lines.append(
            "These are selected party records, not independent "
            "findings or proof of legal entitlement."
        )

        return {
            "mode": "document",
            "action": "source_financial_followup",
            "status": "retrieved",
            "answer": "\n\n".join(lines),
            "sections": [],
            "sources": sources,
            "effective_question": context,
            "verification": {
                "status": "source_passages_matched",
                "scope": "Matched passages only; not authentication."
            }
        }

    except Exception:

        return await _jc_before_refinement(scoped)

