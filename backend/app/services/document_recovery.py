
import re

from backend.app.services.source_reliability import (
    record_text, reference, location
)

PARTY = re.compile(
    r"^\s*who is (?:the )?(petitioner|respondent)"
    r"(?: (?:in|of) (?:my|this|the) case)?\s*\??\s*$",
    re.I
)

def party_question(question):
    return bool(PARTY.fullmatch(question))

def cite(record, text, number):
    return {
        "citation_id": f"S{number}",
        "filename": record.get("filename"),
        "source_document_id": record.get("source_document_id"),
        "source_reference": location(reference(record)),
        "page_number": record.get("page_number"),
        "text": text
    }

def identity_answer(question, records, document_id):

    match = PARTY.fullmatch(question)

    if not match:
        return None

    role = match.group(1).lower()
    sources = []
    names = {}

    for record in records:

        for line in record_text(record).splitlines():

            found = re.match(
                rf"^\s*{role}\s*:\s*(.+?)\s*$",
                line,
                re.I
            )

            if not found:
                continue

            name = found.group(1).strip()
            key = name.casefold()

            if key not in names:
                source = cite(record, line.strip(), len(sources) + 1)
                sources.append(source)
                names[key] = name

    if not sources:
        return None

    lines = []

    for name, source in zip(names.values(), sources):

        lines.append(
            f"{role.title()}: {name} "
            f"[{source['citation_id']}]\n"
            f"Source: {source['filename']}, "
            f"{source['source_reference']}"
        )

    if len(names) > 1:
        lines.insert(
            0,
            "Different names were recorded for this role. "
            "Verify the original documents."
        )

    return {
        "document_id": document_id,
        "question": question,
        "answer": "\n\n".join(lines),
        "status": "answered",
        "mode": "direct_document_fact",
        "sources": sources
    }

def recover(question, records, document_id):

    exact = identity_answer(question, records, document_id)

    if exact:
        return exact

    stop = set(
        "what which who when where how why about tell give "
        "show explain please the this that from with have "
        "does did was were are can should could would "
        "document documents case my your their into "
        "information details".split()
    )

    terms = {
        word for word in re.findall(
            r"[a-z0-9]+", question.lower()
        )
        if len(word) >= 3 and word not in stop
    }

    ranked = []

    for record in records:

        body = " ".join(record_text(record).split())

        if not body or not terms:
            continue

        matches = terms.intersection(
            re.findall(r"[a-z0-9]+", body.lower())
        )

        if len(matches) < min(2, len(terms)):
            continue

        ranked.append((len(matches), record, body, matches))

    ranked.sort(key=lambda item: item[0], reverse=True)

    sources = []
    lines = [
        "AI generation was unavailable. "
        "The following are keyword-matched passages, "
        "not a verified answer or legal conclusion."
    ]

    for _, record, body, matches in ranked[:4]:

        positions = [
            m.start()
            for word in matches
            for m in re.finditer(
                rf"\b{re.escape(word)}\b", body, re.I
            )
        ]

        start = max(0, min(positions) - 150)
        end = min(len(body), start + 650)

        excerpt = body[start:end]

        if start:
            excerpt = "..." + excerpt

        if end < len(body):
            excerpt += "..."

        source = cite(record, excerpt, len(sources) + 1)
        sources.append(source)

        lines.append(
            f"[{source['citation_id']}] "
            f"{source['filename']} | "
            f"{source['source_reference']}\n{excerpt}"
        )

    if not sources:
        lines.append(
            "No sufficiently matching passage was found. "
            "Try a more specific question."
        )

    return {
        "document_id": document_id,
        "question": question,
        "answer": "\n\n".join(lines),
        "sources": sources,
        "mode": "extractive_fallback",
        "status": "partial"
    }
