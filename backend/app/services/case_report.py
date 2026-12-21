
from io import BytesIO
from uuid import UUID
from xml.sax.saxutils import escape
from collections import defaultdict

import re
import httpx

from fastapi import Response, HTTPException
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Table,
    TableStyle, PageBreak, Spacer
)

def register_case_report(app):

    @app.get("/cases/{case_id}/report.pdf")
    async def case_report(
        case_id: UUID,
        compare_case_id: UUID | None = None,
        full_timeline: bool = False
    ):

        case = str(case_id)
        data = {}
        failures = []

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://internal"
        ) as client:

            async def call(method, route, body=None):
                try:
                    response = await client.request(
                        method, route, json=body
                    )
                    response.raise_for_status()
                    result = response.json()

                    if not isinstance(result, dict):
                        return {}, "Invalid response"

                    return result, None

                except httpx.HTTPStatusError as error:
                    return {}, f"HTTP {error.response.status_code}"

                except Exception:
                    return {}, "Module failed"

            data["summary"], error = await call(
                "POST", "/ask", {
                    "document_id": case,
                    "question": "Generate a complete lawyer-ready summary of the entire case."
                }
            )

            if (
                error
                or not data["summary"].get("answer")
                or not data["summary"].get("total_records_analyzed")
            ):
                raise HTTPException(
                    404 if error == "HTTP 404" else 503,
                    "Case briefing unavailable"
                )

            routes = [
                ("timeline", "GET", f"/timeline/{case}", None),
                ("evidence", "GET", f"/cases/{case}/evidence-recommendations", None),
                ("preparation", "GET", f"/cases/{case}/preparation", None),
                ("legal", "GET", f"/cases/{case}/legal-references", None),
                ("judgments", "POST", f"/cases/{case}/similar-judgments", {"limit": 5})
            ]

            for key, method, route, body in routes:

                result, error = await call(method, route, body)

                if key == "preparation" and error == "HTTP 404":
                    result, error = await call(
                        "POST", "/ask", {
                            "document_id": case,
                            "question": "Prepare a case checklist."
                        }
                    )

                if key == "timeline":
                    valid = isinstance(result.get("timeline"), list)
                elif key == "judgments":
                    valid = result.get("status") in ("retrieved", "no_match")
                else:
                    valid = bool(result.get("answer"))

                if error or not valid:
                    failures.append(key + ": unavailable")

                data[key] = result

            if compare_case_id:

                result, error = await call(
                    "POST", "/compare-evidence", {
                        "case_id_a": case,
                        "case_id_b": str(compare_case_id)
                    }
                )

                data["comparison"] = result

                if error or result.get("status") != "compared":
                    failures.append("Comparison unavailable")

        summary = data["summary"]
        answer = summary["answer"]

        events = data["timeline"].get("timeline", [])
        evidence = data["evidence"]
        prep = data["preparation"]
        legal = data["legal"]
        judgments = data["judgments"]
        comparison = data.get("comparison") or {}

        names = {}

        def alias(name):
            if not name:
                return "Source unknown"

            name = str(name)

            if name not in names:
                names[name] = "D" + str(len(names) + 1)

            return names[name]

        for name in summary.get("source_filenames", []):
            if isinstance(name, str):
                alias(name)

        for name in re.findall(
            r"\(([^()\n]+\.pdf),\s*Page\s+\d+\)",
            answer, re.I
        ):
            alias(name)

        def location(source):

            ref = (
                source.get("source_reference")
                or source.get("page_number")
            )

            if isinstance(ref, dict):
                kind = "Page " if ref.get("type") == "page" else str(ref.get("type", "Reference")) + " "
                ref = kind + str(ref.get("number", "?"))

            if isinstance(ref, int):
                ref = "Page " + str(ref)

            ref = re.sub(
                r"^Page\s+", "p. ",
                str(ref or "reference unavailable"),
                flags=re.I
            )

            return alias(
                source.get("filename")
                or source.get("source_document")
            ) + ", " + ref

        def source_map(module):

            return {
                source.get("citation_id"): location(source)
                for source in module.get("sources", [])
                if isinstance(source, dict)
                and source.get("citation_id")
            }

        evidence_map = source_map(evidence)
        prep_map = source_map(prep)
        legal_map = source_map(legal)

        for event in events:
            location(event)

        for finding in comparison.get("findings", []):
            for side in ("document_a", "document_b"):
                for item in finding.get(side, []):
                    location(item.get("source", {}))

        def clean(text):

            text = re.sub(
                r"JurisChron AI\s*/\s*SYNTHETIC TEST RECORD\b.*?Fictional,\s*not an official legal document\s*",
                "",
                str(text),
                flags=re.I | re.S
            )

            for name in sorted(names, key=len, reverse=True):
                text = text.replace(name, names[name])

            text = re.sub(
                r"\b(D\d+)\s*[,|]\s*Page\s+(\d+)",
                r"\1, p. \2",
                text,
                flags=re.I
            )

            return " ".join(
                text.replace("**", "")
                    .replace("\u20b9", "INR ")
                    .split()
            )

        def safe(text):
            return escape(
                str(text).encode(
                    "cp1252", "backslashreplace"
                ).decode("cp1252")
            )

        normal = ParagraphStyle(
            "Normal",
            fontName="Helvetica",
            fontSize=10.7,
            leading=14,
            spaceAfter=5,
            textColor=colors.HexColor("#20334A")
        )

        small = ParagraphStyle(
            "Small",
            parent=normal,
            fontSize=9,
            leading=11.5
        )

        heading = ParagraphStyle(
            "Heading",
            parent=normal,
            fontName="Helvetica-Bold",
            fontSize=14,
            leading=18,
            spaceBefore=10,
            spaceAfter=6,
            keepWithNext=True,
            textColor=colors.HexColor("#146B70")
        )

        title = ParagraphStyle(
            "Title",
            parent=heading,
            fontSize=24,
            leading=29
        )

        cell = ParagraphStyle(
            "Cell",
            parent=normal,
            fontSize=10,
            leading=12.5,
            spaceAfter=0
        )

        header = ParagraphStyle(
            "Header",
            parent=cell,
            fontName="Helvetica-Bold",
            textColor=colors.white
        )

        story = []
        width = A4[0] - 84

        def add(text, style=normal):
            story.append(
                Paragraph(safe(clean(text)), style)
            )

        def section(text):
            add(text, heading)

        def table(headers, rows, ratios):

            if not rows:
                return

            values = [
                [Paragraph(safe(clean(v)), header) for v in headers]
            ]

            values += [
                [Paragraph(safe(clean(v)), cell) for v in row]
                for row in rows
            ]

            t = Table(
                values,
                colWidths=[width * x for x in ratios],
                repeatRows=1
            )

            t.setStyle(TableStyle([
                ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#132C45")),
                ("ROWBACKGROUNDS", (0,1), (-1,-1), [
                    colors.white,
                    colors.HexColor("#EFF5F7")
                ]),
                ("VALIGN", (0,0), (-1,-1), "TOP"),
                ("LINEBELOW", (0,1), (-1,-1), 0.3, colors.lightgrey),
                ("TOPPADDING", (0,0), (-1,-1), 5),
                ("BOTTOMPADDING", (0,0), (-1,-1), 5)
            ]))

            story.append(t)
            story.append(Spacer(1, 5))

        groups = defaultdict(list)
        group = ""

        for raw in answer.splitlines():

            line = raw.strip()

            match = re.match(
                r"^(?:#{1,6}\s*)?\d+\.\s+(.+)$",
                line
            )

            if match:
                group = match.group(1)
            elif line.startswith(("- ", "* ")):
                groups[group].append(line[2:])

        def select(pattern):

            return list(dict.fromkeys(
                line
                for name, lines in groups.items()
                if re.search(pattern, name, re.I)
                for line in lines
            ))

        # PAGE 1 - CASE OVERVIEW

        add("JurisChron AI", small)
        add("Case at a glance", title)

        if re.search(
            r"synthetic test record|fictional commercial dispute|fictional tribunal",
            answer + " " + prep.get("answer", ""),
            re.I
        ):
            add("Fictional test case", small)

        add(
            "Saved document statements, not verified "
            "court findings or legal advice.",
            small
        )

        section("1. Case overview")

        overview = (
            select("parties|case identification")[:6]
            + select("claims, replies|claims and|disputed facts|case background")[:4]
        )

        if not overview:
            overview = [
                x for x in answer.splitlines()
                if x.strip() and not x.startswith("#")
            ][:7]

        for line in overview:
            add("- " + line)

        section("2. Money mentioned in the documents")

        rows = []

        for line in select("financial figures|financial overview")[:8]:

            if line.lower().startswith("arithmetic check:"):
                continue

            key, sep, value = line.partition(":")

            rows.append(
                [key, value] if sep
                else ["Recorded amount", key]
            )

        table(
            ["Item", "Recorded amount"],
            rows,
            [.40, .60]
        )

        if not rows:
            add("No separate financial overview returned.", small)

        add(
            "A claimed balance or loss is not a court award.",
            small
        )

        gaps = [
            x for x in select("evidence gaps")
            if re.search(
                r"no jointly signed change order|no signed.*approval|no final award",
                x, re.I
            )
        ]

        if gaps:
            section("Other recorded gaps")

            for line in gaps[:2]:
                add("- " + line)

        add(
            "Unavailable modules: "
            + (", ".join(failures) or "None reported")
            + ". Selected details only. Full case records remain saved.",
            small
        )

        story.append(PageBreak())

        # PAGE 2 - TIMELINE AND COMPARISON

        section("3. Important dates")

        items = []
        seen = set()

        for event in events:

            date = str(
                event.get("date")
                or event.get("date_iso")
                or "Undated"
            )

            text = re.sub(
                r"^" + re.escape(date) + r"\s*[:|\-]\s*",
                "",
                str(event.get("event", ""))
            )

            key = (date, text, location(event))

            if text and key not in seen:
                seen.add(key)
                items.append(key)

        count = len(items)

        indexes = set(range(count))

        if count > 12 and not full_timeline:

            indexes = {0, count - 1}

            patterns = [
                "scope finalized|contract signed",
                "equipment delivered|gate receipt",
                "site.delivery payment|payment confirmed",
                "contractual target|missed deadline",
                "inspection report|inspection",
                "claim submitted|dispute registered",
                "preliminary hearing|first hearing",
                "adjournment|adjourned",
                "direction to produce|supplemental evidence direction",
                "final entry|updated case status"
            ]

            for pattern in patterns:

                matches = [
                    i for i, item in enumerate(items)
                    if i not in indexes
                    and re.search(pattern, item[1], re.I)
                ]

                if matches and len(indexes) < 12:
                    indexes.add(matches[0])

            for i in range(12):

                if len(indexes) >= 12:
                    break

                indexes.add(round(i * (count - 1) / 11))

        add(
            f"Showing {len(indexes)} of {count} distinct saved events. "
            "A scheduled hearing does not prove it occurred.",
            small
        )

        table(
            ["Date", "Recorded event", "Source"],
            [items[i] for i in sorted(indexes)],
            [.22, .57, .21]
        )

        section("4. Compare evidence")

        if comparison.get("status") == "compared":

            add(
                f"Potential discrepancies: "
                f"{comparison.get('potential_discrepancies', 0)} | "
                f"Matching records: "
                f"{comparison.get('matching_records', 0)}"
            )

            rows = []

            for finding in comparison.get("findings", []):

                def side(key):

                    return "; ".join(
                        f"{v.get('value', 'Not stated')} "
                        f"({location(v.get('source', {}))})"
                        for v in finding.get(key, [])
                    ) or "Not available"

                status = {
                    "potential_discrepancy": "Different",
                    "matching_recorded_values": "Match"
                }.get(finding.get("finding_type"), "Review")

                rows.append([
                    str(finding.get("record_id", ""))
                    + " - "
                    + str(finding.get("field", "")).replace("_", " "),
                    side("document_a"),
                    side("document_b"),
                    status
                ])

            table(
                ["Record / field", "Record A", "Record B", "Result"],
                rows,
                [.30, .27, .27, .16]
            )

            add(
                "Differences need verification. "
                "They do not establish fraud or liability.",
                small
            )

        else:
            add("No comparison requested or available.", small)

        section("Source key")

        for name, label in names.items():
            story.append(
                Paragraph(safe(label + " = " + name), small)
            )

        add("p. = original source PDF page.", small)

        story.append(PageBreak())

        # PAGE 3 - CASE PREPARATION

        section("5. What to collect and check")

        rows = []
        label = ""
        docs = []
        refs = ""

        def flush():

            if label and docs:
                rows.append([
                    label,
                    "; ".join(docs),
                    refs or "Not listed"
                ])

        for raw in evidence.get("answer", "").splitlines():

            line = raw.strip()

            match = re.match(
                r"^(.+?)\s*\((review_first|review|high_priority|priority)\)$",
                line,
                re.I
            )

            if match:

                flush()

                label = match.group(1)
                docs = []
                refs = ""

            elif line.startswith("- "):
                docs.append(line[2:])

            elif line.startswith("References:"):

                parts = defaultdict(list)

                for ident in re.findall(r"[A-Za-z]+\d+", line):

                    m = re.fullmatch(
                        r"(D\d+), p\. (\d+)",
                        evidence_map.get(ident, "")
                    )

                    if m:
                        parts[m.group(1)].append(int(m.group(2)))

                refs = "; ".join(
                    d + ", pp. " + ", ".join(
                        map(str, sorted(set(pages)))
                    )
                    for d, pages in parts.items()
                )

        flush()

        table(
            ["Area", "Documents to review or obtain", "Sources"],
            rows,
            [.24, .53, .23]
        )

        if not rows:
            for line in [
                x for x in evidence.get("answer", "").splitlines()
                if x.strip().startswith("- ")
            ][:8]:
                add(line)

        add(
            "Suggestions only. Missing mentions do not "
            "prove a document is absent.",
            small
        )

        section("Recorded issues or requests")

        group = ""
        selected = set()

        for raw in prep.get("answer", "").splitlines():

            line = raw.strip()

            if re.match(
                r"^(High priority|Review financial|Verify current)",
                line,
                re.I
            ):
                group = line

            elif (
                group
                and group not in selected
                and len(selected) < 3
                and line.startswith("- [")
            ):

                if (
                    "disputed records" in group.lower()
                    or "financial" in group.lower()
                ):
                    continue

                match = re.match(
                    r"^-\s*\[([A-Za-z]+\d+)\]\s+.*?\|\s*Page\s*\d+\s*:\s*(.+)",
                    line,
                    re.I
                )

                if match:

                    body = match.group(2)

                    if (
                        group.lower().startswith("verify current")
                        and not re.search(
                            "remain open|final judgment|case status",
                            body,
                            re.I
                        )
                    ):
                        continue

                    add(
                        "- " + body + " ["
                        + prep_map.get(match.group(1), match.group(1))
                        + "]"
                    )

                    selected.add(group)

        section("6. Legal references and research")

        clauses = defaultdict(list)

        for raw in legal.get("answer", "").splitlines():

            line = raw.strip()

            if line.lower().startswith("no explicit statutory"):
                add(line)

            elif line.startswith("- "):

                match = re.match(
                    r"-\s*Clause\s+([\w.()\-/]+)\s*\(contract clause, not a verified statutory provision\)\s*\[([A-Za-z]+\d+)\]",
                    line,
                    re.I
                )

                if match:

                    clauses[
                        legal_map.get(match.group(2), match.group(2))
                    ].append(match.group(1))

                else:

                    add(re.sub(
                        r"\[([A-Za-z]+\d+)\]",
                        lambda m: "[" + legal_map.get(m.group(1), m.group(1)) + "]",
                        line
                    ))

        for loc, terms in clauses.items():
            add(
                "Contract clauses: "
                + ", ".join(terms)
                + " (" + loc + "). Not statutory provisions."
            )

        section("Judgments to review")

        for judgment in judgments.get("results", [])[:3]:

            pages = sorted({
                match["pdf_page"]
                for match in judgment.get("matches", [])
                if isinstance(match.get("pdf_page"), int)
            })

            name = safe(judgment.get("title", "Untitled"))
            url = str(judgment.get("source_url") or "")

            if url.startswith("https://"):

                name = (
                    '<link href="'
                    + escape(url, {'"': "&quot;"})
                    + '" color="#146B70">'
                    + name
                    + '</link>'
                )

            story.append(Paragraph(
                name + safe(
                    " | PDF pp. "
                    + ", ".join(map(str, pages))
                ),
                normal
            ))

        add(
            "Local research matches only. "
            "Relevance and applicability are not established.",
            small
        )

        def footer(canvas, doc):

            canvas.setFont("Helvetica", 9)
            canvas.setFillColor(colors.HexColor("#526477"))

            canvas.drawString(
                42, 25, "Private case review"
            )

            canvas.drawRightString(
                A4[0] - 42, 25, f"Page {doc.page}"
            )

        buffer = BytesIO()

        SimpleDocTemplate(
            buffer,
            pagesize=A4,
            leftMargin=42,
            rightMargin=42,
            topMargin=36,
            bottomMargin=48,
            title="Compact case report"
        ).build(
            story,
            onFirstPage=footer,
            onLaterPages=footer
        )

        return Response(
            buffer.getvalue(),
            media_type="application/pdf",
            headers={
                "Content-Disposition":
                    'attachment; filename="Compact_Report.pdf"',
                "Cache-Control": "no-store"
            }
        )
