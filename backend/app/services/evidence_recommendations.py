
import re

from backend.app.services.source_reliability import (
    compact, record_text, reference, location
)

RULES = [
    (
        "Contract and authorization",
        r"\b(?:contract|agreement|purchase order|work order|change proposal|CO-\d+|amendment)\b",
        ["Signed contract and annexures",
         "Purchase orders and authorized amendments"],
        "Confirm agreed obligations, scope and authorization."
    ),
    (
        "Delivery and performance",
        r"\b(?:delivery|delivered|GRN-\d+|dispatch|installation|performance trial|completion)\b",
        ["Delivery challans and goods receipt records",
         "Installation logs and completion records"],
        "Reconcile delivery and completion dates."
    ),
    (
        "Invoice and payment",
        r"\b(?:invoice|INV-\d+|payment|ledger|outstanding balance|bank transfer|receipt)\b",
        ["Original invoices and revisions",
         "Ledger entries, receipts and bank transfer records"],
        "Reconcile amounts charged, paid and disputed."
    ),
    (
        "Inspection and acceptance",
        r"\b(?:inspection|IR-\d+|defects?|acceptance certificate|test report|safety checks?|commissioning)\b",
        ["Original inspection reports and test logs",
         "Signed acceptance or rejection records, if available"],
        "Compare recorded findings and acceptance status."
    ),
    (
        "Loss or damages",
        r"\b(?:damages|disruption loss|lost revenue|financial loss|loss calculation|compensation)\b",
        ["Underlying loss calculations",
         "Genuine accounts and supporting expense documents"],
        "Review the basis and evidence for claimed losses."
    ),
    (
        "Correspondence",
        r"\b(?:email|e-mail|notice|letter|correspondence|messages?|meeting minutes)\b",
        ["Original messages and notices with dates",
         "Replies and relevant meeting minutes"],
        "Verify communications in their full context."
    ),
    (
        "Witness accounts",
        r"\b(?:witness|statement|affidavit|testimony|attendance sheet)\b",
        ["Original witness accounts and signed statements, if available",
         "Records corroborating the stated events"],
        "Compare recollections with contemporaneous records."
    ),
    (
        "Proceedings",
        r"\b(?:hearing|tribunal|court order|adjournment|petition|respondent records|case status|court filing)\b",
        ["Latest official case status, orders and filings",
         "Earlier orders or notices referred to in the records"],
        "Confirm the current procedural position with counsel."
    ),
    (
        "Incident records",
        r"\b(?:FIR|police complaint|incident report|medical report|injury|accident)\b",
        ["Incident records and complaint copies, if lawfully available",
         "Relevant medical or other supporting records"],
        "Confirm the factual record and preserve genuine documents."
    ),
    (
        "Property records",
        r"\b(?:sale deed|title deed|lease deed|tenancy|possession|land records)\b",
        ["Registered deeds and relevant title or tenancy records",
         "Possession records and supporting correspondence"],
        "Verify the documents underlying property or tenancy assertions."
    ),
    (
        "Employment records",
        r"\b(?:employment contract|termination letter|salary|wage slip|service certificate)\b",
        ["Employment terms and relevant correspondence",
         "Payroll and attendance records"],
        "Review employment and payment records."
    )
]

GAP = re.compile(
    r"\b(?:disputed?|discrepancy|conflicting|unsigned|"
    r"not produced|not submitted|no (?:jointly |common )?signed|"
    r"awaiting originals|missing|not available|unresolved|not provided)\b",
    re.I
)

def evidence_recommendations(case_id, records):

    inventory = {}
    rows = []

    for r in records:

        key = (
            r.get("source_document_id"),
            r.get("filename")
        )

        inventory[key] = inventory.get(key, 0) + 1

        text = compact(record_text(r))

        if text:
            rows.append((r, text))

    sources = []
    recommendations = []

    for title, pattern, docs, purpose in RULES:

        matches = []

        for r, text in rows:

            snippets = []

            for match in re.finditer(pattern, text, re.I):

                quote = text[
                    max(0, match.start()-110):
                    min(len(text), match.end()+150)
                ]

                flagged = bool(GAP.search(quote))
                snippets.append((flagged, quote))

            if snippets:

                flagged, quote = max(
                    snippets, key=lambda x: x[0]
                )

                matches.append((flagged, r, quote))

        if not matches:
            continue

        matches.sort(key=lambda item: not item[0])

        refs = []
        used = set()

        for flagged, r, quote in matches:

            key = (
                r.get("source_document_id"),
                r.get("filename"),
                location(reference(r))
            )

            if key in used:
                continue

            used.add(key)

            sid = f"E{len(sources)+1}"

            sources.append({
                "citation_id": sid,
                "filename": r.get("filename"),
                "source_document_id": r.get("source_document_id"),
                "source_reference": location(reference(r)),
                "page_number": r.get("page_number"),
                "text": quote,
                "possible_gap_or_dispute_wording": flagged
            })

            refs.append(sid)

            if len(refs) == 3:
                break

        recommendations.append({
            "category": title,
            "priority": (
                "review_first"
                if any(m[0] for m in matches)
                else "review"
            ),
            "documents_to_verify": docs,
            "purpose": purpose,
            "availability": "not_verified",
            "source_ids": refs,
            "matching_records": len(matches)
        })

    recommendations.sort(
        key=lambda item: item["priority"] != "review_first"
    )

    limitation = (
        "Rule-based preparation suggestions, not legal requirements "
        "or court directions. A mention does not prove a document "
        "was uploaded or exists. A missing mention does not prove "
        "evidence is absent. Confirm relevance and lawful access "
        "with counsel; preserve genuine originals."
    )

    lines = [
        "Evidence and document recommendations",
        limitation
    ]

    for item in recommendations:

        lines.append(
            item["category"] + " (" + item["priority"] + ")\n"
            + "\n".join(
                "- " + d for d in item["documents_to_verify"]
            )
            + "\nReason: " + item["purpose"]
            + "\nReferences: " + ", ".join(item["source_ids"])
        )

    if not recommendations:
        lines.append(
            "No matching document categories found. "
            "Manually review the records."
        )

    return {
        "case_id": case_id,
        "document_id": case_id,
        "mode": "evidence_recommendations",
        "status": (
            "review_suggestions" if recommendations
            else "no_matches"
        ),
        "total_records_analyzed": len(records),
        "document_inventory": [
            {
                "source_document_id": k[0],
                "filename": k[1],
                "record_count": n
            }
            for k, n in inventory.items()
        ],
        "recommendations": recommendations,
        "sources": sources,
        "answer": "\n\n".join(lines),
        "limitation": limitation
    }
