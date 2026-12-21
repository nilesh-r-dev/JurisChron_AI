
import os
import re

from pathlib import Path
from uuid import UUID, uuid4

import httpx

from fastapi import HTTPException
from fastapi.responses import FileResponse

ROOT = (
    Path(os.environ.get("LOCALAPPDATA") or Path.home())
    / "JurisChron_AI"
    / "chat_reports"
)

def is_pdf_request(question):

    q = " ".join(
        str(question).lower().strip().split()
    )

    if re.search(
        r"\b(?:do not|don't|dont|never|no need to)\s+(?:create|generate|make|download|export|save)",
        q
    ):
        return False

    if q.strip(" .!?") in {
        "pdf", "pdf report", "case report pdf"
    }:
        return True

    if re.search(
        r"\b(?:what is|what's|explain|read|summarize|analyse|analyze|upload)\b",
        q
    ):
        return False

    return bool(
        re.search(r"\bpdf\b", q)
        and re.search(
            r"\b(?:want|need|make|create|generate|export|download|save|give|send|produce|prepare)\b",
            q
        )
    ) or bool(
        re.search(
            r"\b(?:download|export)\b.*\b(?:case report|report)\b",
            q
        )
    )

async def pdf_reply(app, request):

    question = str(
        getattr(request, "question", "") or ""
    )

    if not is_pdf_request(question):
        return None

    def result(status, answer, **extra):

        return {
            "mode": "document",
            "action": "pdf_report",
            "status": status,
            "answer": answer,
            "sections": [],
            **extra
        }

    try:

        case = str(UUID(str(
            getattr(request, "case_id", None)
        )))

    except (TypeError, ValueError, AttributeError):

        return result(
            "clarification_required",
            "Please select or upload a case first. "
            "Then ask me to generate its PDF report."
        )

    params = {}

    other = getattr(request, "compare_case_id", None)

    if other:

        try:
            params["compare_case_id"] = str(UUID(str(other)))

        except (TypeError, ValueError, AttributeError):

            return result(
                "clarification_required",
                "Please select a valid second case record."
            )

    if re.search(
        r"\b(?:full|complete|all)\s+(?:case\s+)?timeline\b",
        question.lower()
    ):
        params["full_timeline"] = "true"

    try:

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://internal"
        ) as client:

            response = await client.get(
                f"/cases/{case}/report.pdf",
                params=params
            )

        if response.status_code != 200:

            return result(
                "unavailable",
                f"PDF report could not be generated "
                f"(HTTP {response.status_code}). "
                "Check the selected case."
            )

        if not response.content.startswith(b"%PDF-"):

            return result(
                "unavailable",
                "The report service did not return a valid PDF."
            )

        report_id = uuid4()

        ROOT.mkdir(parents=True, exist_ok=True)

        path = ROOT / f"{report_id}.pdf"
        temp = path.with_suffix(".tmp")

        try:
            temp.write_bytes(response.content)
            temp.replace(path)

        finally:
            temp.unlink(missing_ok=True)

        link = f"/chat/reports/{report_id}.pdf"

        return result(
            "ok",
            f"Your case PDF is ready. "
            f"[Download PDF](http://127.0.0.1:8000{link})",
            case_id=case,
            report_id=str(report_id),
            download_url=link
        )

    except Exception:

        return result(
            "unavailable",
            "Unable to generate or save the PDF. "
            "Check the local report service and try again."
        )

def register_pdf_download(app):

    @app.get("/chat/reports/{report_id}.pdf")
    def download_chat_report(report_id: UUID):

        path = ROOT / f"{report_id}.pdf"

        if not path.is_file():
            raise HTTPException(404, "Report not found")

        return FileResponse(
            path,
            media_type="application/pdf",
            filename="Case_Report.pdf",
            headers={"Cache-Control": "no-store"}
        )
