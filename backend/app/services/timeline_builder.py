import re
from datetime import datetime

DATE_PATTERN = re.compile(
    r"\b(?:"
    r"\d{1,2}\s+(?:January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\s+\d{4}"
    r"|"
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\s+\d{1,2},?\s+\d{4}"
    r"|"
    r"\d{1,2}[/-]\d{1,2}[/-]\d{4}"
    r")\b",
    re.IGNORECASE
)

PARAGRAPH_PATTERN = re.compile(
    r"^\[PARAGRAPH\s+(\d+)\]\s*",
    re.IGNORECASE
)

TABLE_PATTERN = re.compile(
    r"^\[TABLE\s+(\d+)\s+ROW\s+(\d+)\]\s*",
    re.IGNORECASE
)

DATE_FORMATS = [
    "%d %B %Y", "%d %b %Y",
    "%B %d %Y", "%B %d, %Y",
    "%b %d %Y", "%b %d, %Y",
    "%d/%m/%Y", "%d-%m-%Y"
]


def parse_date(date_string):
    for date_format in DATE_FORMATS:
        try:
            return datetime.strptime(date_string.strip(), date_format)
        except ValueError:
            continue
    return None


def build_timeline(text):
    explicit = {}
    fallback = {}
    current_page = None

    for raw in text.splitlines():
        line = raw.strip()

        page = re.fullmatch(
            r"---\s*Page\s+(\d+)\s*---", line, re.I
        )

        if page:
            current_page = int(page.group(1))
            continue

        if not line:
            continue

        paragraph = PARAGRAPH_PATTERN.match(line)
        table = TABLE_PATTERN.match(line)

        clean = TABLE_PATTERN.sub(
            "", PARAGRAPH_PATTERN.sub("", line)
        ).strip()

        leading = DATE_PATTERN.match(clean)

        for match in DATE_PATTERN.finditer(clean):
            parsed = parse_date(match.group())

            if not parsed:
                continue

            day = parsed.strftime("%Y-%m-%d")
            is_heading = bool(leading and match.start() == 0)

            item = {
                "date": day,
                "event": clean,
                "source_text": clean
            }

            if paragraph:
                item["source_reference"] = {
                    "type": "paragraph",
                    "number": int(paragraph.group(1))
                }

            elif table:
                item["source_reference"] = {
                    "type": "table_row",
                    "table_number": int(table.group(1)),
                    "row_number": int(table.group(2))
                }

            elif current_page:
                item["source_reference"] = {
                    "type": "page",
                    "number": current_page
                }

            if is_heading:
                key = (
                    day,
                    re.sub(r"\s+", " ", clean).casefold(),
                    str(item.get("source_reference"))
                )
                explicit.setdefault(key, item)

            elif (
                day not in fallback
                or len(clean) < len(fallback[day]["event"])
            ):
                fallback[day] = item

    days = {item["date"] for item in explicit.values()}

    output = list(explicit.values()) + [
        item for day, item in fallback.items()
        if day not in days
    ]

    return sorted(output, key=lambda item: item["date"])


if __name__ == "__main__":
    sample_text = """
[PARAGRAPH 5] 05 January 2025: Commercial agreement signed.
[PARAGRAPH 6] 07 January 2025: Advance payment received.
[TABLE 1 ROW 2] 10 January 2025: Production started.
"""

    for event in build_timeline(sample_text):
        print(event)
