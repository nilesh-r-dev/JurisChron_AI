
import re

from datetime import date
from decimal import Decimal
from collections import defaultdict
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel

from backend.app.services.source_reliability import (
    record_text,
    identity
)

from backend.app.services.document_recovery import cite

IDENTIFIER = r"(?P<identifier>[A-Z]{1,12}-\d+[A-Z]?)"

DATE = (
    r"\d{1,2}\s+"
    r"(?:January|February|March|April|May|June|July|"
    r"August|September|October|November|December|"
    r"Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
    r"\s+\d{4}"
)

MONEY = (
    r"(?:INR|Rs\.?|\u20b9)"
    r"\s*\d+(?:,\d+)*(?:\.\d{1,2})?"
)

COUNT = (
    r"\d+|zero|one|two|three|four|five|"
    r"six|seven|eight|nine|ten"
)

PATTERNS = [

    (
        "delivery_date",
        r"\bgate\s+receipt\s+" + IDENTIFIER
        + r"\s+(?:records?|recorded|states?|shows?)"
        + r"\s+[^.!?]{0,100}?"
        + r"\b(?:physical\s+arrival|delivery|unloading)\b"
        + r"[^.!?]{0,180}?\bon\s+"
        + r"(?P<value>" + DATE + r")"
    ),

    (
        "invoice_amount",
        r"\binvoice\s+" + IDENTIFIER
        + r"[^.!?]{0,240}?"
        + r"\b(?:invoice\s+(?:total|amount)|"
        + r"site[- ]delivery\s+instalment)"
        + r"\s*(?:as|of|is|was|:|=)\s*"
        + r"(?P<value>" + MONEY + r")"
    ),

    (
        "unresolved_defects",
        r"(?P<scope>" + DATE + r")"
        + r"\s*:\s*inspection(?:\s+report)?\s+"
        + IDENTIFIER
        + r"[^.!?]{0,220}?"
        + r"\b(?:records?|recorded|states?)\s+"
        + r"(?P<value>" + COUNT + r")"
        + r"\s+unresolved\s+defects?"
    ),

    (
        "one_hour_trial_cartons",
        r"\b" + IDENTIFIER
        + r"\s+(?:records?|recorded)\s+"
        + r"(?P<value>\d+)\s+cartons\s+"
        + r"(?:in|for|during)\s+(?:one|1)[ -]hour\b"
    ),

    (
        "one_hour_trial_cartons",
        r"\bperformance\s+trial\s+" + IDENTIFIER
        + r"[^.!?]{0,150}?"
        + r"\b(?:recorded at|records?)\s+"
        + r"(?P<value>\d+)\s+cartons\s+"
        + r"(?:in|for|during)\s+(?:one|1)[ -]hour\b"
    )
]

WORDS = {
    name: number
    for number, name in enumerate(
        "zero one two three four five six seven eight nine ten".split()
    )
}

MONTHS = {
    name: number
    for number, name in enumerate(
        "jan feb mar apr may jun jul aug sep oct nov dec".split(),
        1
    )
}

def normalize_date(value):

    day, month, year = value.split()

    return date(
        int(year),
        MONTHS[month[:3].lower()],
        int(day)
    ).isoformat()

def normalize(field, value):

    if field == "delivery_date":
        return normalize_date(value)

    if field == "invoice_amount":

        numeric = re.sub(r"[^0-9.]", "", value)

        if numeric.count(".") > 1:
            numeric = numeric.lstrip(".")

        return format(
            Decimal(numeric.lstrip(".")).normalize(),
            "f"
        )

    if field == "unresolved_defects":

        value = value.lower()

        if value in WORDS:
            return str(WORDS[value])

        return str(int(value))

    return str(int(value))

def extract_claims(records, side):

    claims = []
    seen = set()

    for record in records:

        text = " ".join(record_text(record).split())

        if not text:
            continue

        for field, pattern in PATTERNS:

            for match in re.finditer(pattern, text, re.I):

                try:

                    identifier = match.group("identifier").upper()
                    raw_value = match.group("value")

                    value = normalize(field, raw_value)

                    scope = match.groupdict().get("scope") or ""

                    if scope:
                        scope = normalize_date(scope)

                    key = (
                        identifier,
                        field,
                        scope,
                        value,
                        record.get("source_document_id"),
                        record.get("filename"),
                        record.get("page_number"),
                        match.group(0)
                    )

                    if key in seen:
                        continue

                    seen.add(key)

                    source = cite(
                        record,
                        match.group(0),
                        len(claims) + 1
                    )

                    source["citation_id"] = (
                        side + str(len(claims) + 1)
                    )

                    claims.append({
                        "record_id": identifier,
                        "field": field,
                        "scope": scope,
                        "value": raw_value,
                        "normalized_value": value,
                        "source": source
                    })

                except (ValueError, KeyError, ArithmeticError):
                    continue

    return claims

def group_claims(claims):

    groups = defaultdict(list)

    for item in claims:

        key = (
            item["record_id"],
            item["field"],
            item["scope"]
        )

        groups[key].append(item)

    return groups

def normalize_name(name):

    return re.sub(r"[^a-z0-9]", "", name.lower())

def compare_records(records_a, records_b):

    identity_a = identity(records_a)
    identity_b = identity(records_b)

    numbers_a = {
        re.sub(r"\s+", "", value).upper()
        for value in identity_a["case_number"]
    }

    numbers_b = {
        re.sub(r"\s+", "", value).upper()
        for value in identity_b["case_number"]
    }

    parties_conflict = False

    for role in ("petitioner", "respondent"):

        names_a = {
            normalize_name(value)
            for value in identity_a[role]
        }

        names_b = {
            normalize_name(value)
            for value in identity_b[role]
        }

        if names_a and names_b and names_a.isdisjoint(names_b):
            parties_conflict = True

    if (
        len(numbers_a) != 1
        or numbers_a != numbers_b
        or parties_conflict
    ):

        return {
            "status": "clarification_required",
            "message": (
                "Matching case identity could not be "
                "established confidently."
            ),
            "findings": []
        }

    a = group_claims(extract_claims(records_a, "A"))
    b = group_claims(extract_claims(records_b, "B"))

    findings = []

    for key in sorted(set(a) & set(b)):

        values_a = {
            item["normalized_value"]
            for item in a[key]
        }

        values_b = {
            item["normalized_value"]
            for item in b[key]
        }

        if len(values_a) != 1 or len(values_b) != 1:
            finding_type = "multiple_recorded_versions"

        elif values_a == values_b:
            finding_type = "matching_recorded_values"

        else:
            finding_type = "potential_discrepancy"

        findings.append({
            "record_id": key[0],
            "field": key[1],
            "scope": key[2],
            "finding_type": finding_type,
            "document_a": a[key],
            "document_b": b[key]
        })

    unpaired = []

    for side, groups, other in [
        ("A", a, b),
        ("B", b, a)
    ]:

        for key in sorted(set(groups) - set(other)):

            unpaired.append({
                "side": side,
                "record_id": key[0],
                "field": key[1],
                "scope": key[2]
            })

    return {
        "status": "compared" if findings else "insufficient_evidence",
        "case_number": next(iter(numbers_a)),
        "total_findings": len(findings),
        "potential_discrepancies": sum(
            f["finding_type"] == "potential_discrepancy"
            for f in findings
        ),
        "matching_records": sum(
            f["finding_type"] == "matching_recorded_values"
            for f in findings
        ),
        "multiple_version_findings": sum(
            f["finding_type"] == "multiple_recorded_versions"
            for f in findings
        ),
        "findings": findings,
        "unpaired_fields": unpaired,
        "method": "rule_based_source_linked_comparison",
        "limitation": (
            "Compares supported fields associated with the same "
            "record identifier. Different values may reflect "
            "versions or differing scopes. Findings require "
            "verification and do not establish fraud, breach "
            "or liability. Unpaired fields do not prove that "
            "documents are missing."
        )
    }

class CompareEvidenceRequest(BaseModel):

    case_id_a: UUID
    case_id_b: UUID

    source_document_id_a: UUID | None = None
    source_document_id_b: UUID | None = None

def register_evidence_audit(app, load_records):

    @app.post("/compare-evidence")

    def compare_evidence(request: CompareEvidenceRequest):

        if request.case_id_a == request.case_id_b:

            if (
                not request.source_document_id_a
                or not request.source_document_id_b
                or request.source_document_id_a
                   == request.source_document_id_b
            ):

                raise HTTPException(
                    400,
                    "Select different cases or distinct source documents."
                )

        try:

            a = load_records(str(request.case_id_a))
            b = load_records(str(request.case_id_b))

        except FileNotFoundError:

            raise HTTPException(404, "Case records not found.")

        if request.source_document_id_a:

            a = [
                item for item in a
                if item.get("source_document_id")
                == str(request.source_document_id_a)
            ]

        if request.source_document_id_b:

            b = [
                item for item in b
                if item.get("source_document_id")
                == str(request.source_document_id_b)
            ]

        if not a or not b:
            raise HTTPException(404, "Source records not found.")

        result = compare_records(a, b)

        result["case_id_a"] = str(request.case_id_a)
        result["case_id_b"] = str(request.case_id_b)

        return result
