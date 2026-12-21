
import re
from datetime import datetime


# Supports dates such as:
# 10 January 2024
# 10 Jan 2024
# January 10, 2024
# 10/01/2024
# 10-01-2024

DATE_PATTERN = re.compile(
    r"\b(?:"
    r"\d{1,2}\s+"
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December|"
    r"Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)"
    r"\s+\d{4}"
    r"|"
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December|"
    r"Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)"
    r"\s+\d{1,2},?\s+\d{4}"
    r"|"
    r"\d{1,2}[/-]\d{1,2}[/-]\d{4}"
    r")\b",
    re.IGNORECASE
)


def extract_case_number(text):
    patterns = [
        r"(?:Case\s*(?:No\.?|Number)|CNR)\s*[:\-]?\s*([A-Z0-9/.-]+)",
        r"Sample Civil Case No\.?\s*[:\-]?\s*([A-Z0-9/.-]+)"
    ]

    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return match.group(1)

    return None


def extract_dates(text):
    dates = DATE_PATTERN.findall(text)
    return list(dict.fromkeys(dates))


def extract_legal_sections(text):
    pattern = r"\bSection\s+\d+[A-Z]?(?:\s+[A-Z]+)?\b"
    return list(dict.fromkeys(re.findall(pattern, text, re.IGNORECASE)))


def extract_parties(text):
    petitioner = re.search(
        r"^\s*Petitioner\s*:\s*(.+)$",
        text,
        re.IGNORECASE | re.MULTILINE
    )

    respondent = re.search(
        r"^\s*Respondent\s*:\s*(.+)$",
        text,
        re.IGNORECASE | re.MULTILINE
    )

    return {
        "petitioner": petitioner.group(1).strip() if petitioner else None,
        "respondent": respondent.group(1).strip() if respondent else None
    }


def extract_legal_information(text):
    return {
        "case_number": extract_case_number(text),
        "dates": extract_dates(text),
        "legal_sections": extract_legal_sections(text),
        "parties": extract_parties(text)
    }


if __name__ == "__main__":
    sample = """
    10 January 2024: Loan transferred.
    05 July 2024: Next hearing.
    15/03/2024: Another event.
    """

    print(extract_legal_information(sample))
