
import re
import sqlite3
from contextlib import closing
from pathlib import Path

DB = Path(__file__).resolve().parents[3] / "legal_library" / "law_index.db"

ALIASES = {
    "IPC": "ipc|indian penal code",
    "BNS": "bns|bharatiya nyaya sanhita",
    "CrPC": r"crpc|cr\.p\.c\.?|code of criminal procedure",
    "BNSS": "bnss|bharatiya nagarik(?:a)? suraksha sanhita",
    "IEA": "iea|indian evidence act|evidence act",
    "BSA": "bsa|bharatiya sakshya adhiniyam",
    "ContractAct": "ica|indian contract act|contract act",
    "Constitution": "constitution of india|indian constitution|constitution",
    "CPC": r"cpc|c\.p\.c\.?|code of civil procedure|civil procedure code",
    "LimitationAct": "limitation act",
    "SpecificReliefAct": "specific relief act",
    "ArbitrationAct": "arbitration and conciliation act|arbitration act",
    "CommercialCourtsAct": "commercial courts act",
    "ConsumerProtectionAct": "consumer protection act",
    "ITAct": "information technology act|it act",
    "NegotiableInstrumentsAct": "negotiable instruments act|ni act",
    "TransferOfPropertyAct": "transfer of property act|tpa",
    "HinduMarriageAct": "hindu marriage act|hma",
    "SpecialMarriageAct": "special marriage act",
    "DomesticViolenceAct": "protection of women from domestic violence act|domestic violence act|pwdva",
    "MotorVehiclesAct": "motor vehicles act|mv act",
    "RegistrationAct": "registration act",
    "SaleOfGoodsAct": "sale of goods act",
    "MaharashtraRentControlAct": "maharashtra rent control act",
    "RTIAct": "right to information act|rti act",
    "POCSOAct": "pocso(?: act)?|protection of children from sexual offences act",
    "NDPSAct": "ndps(?: act)?|narcotic drugs and psychotropic substances act",
    "CompaniesAct": "companies act",
    "IBC": "ibc|insolvency and bankruptcy code",
    "LegalServicesAct": "legal services authorities act",
    "RERA": r"rera|real estate\s*\(?regulation and development\)?\s*act",
    "SCSTAct": "sc/st act|sc st act|prevention of atrocities act",
    "IndianSuccessionAct": "indian succession act",
    "HinduSuccessionAct": "hindu succession act",
    "FamilyCourtsAct": "family courts act",
    "MediationAct": "mediation act",
}

NUMBER = r"[1-9]\d{0,2}[a-z]{0,3}(?:\s*\(\s*[a-z0-9]+\s*\))*"
MARK = r"(?:sections?|sec\.?|articles?|art\.?)"

STOP = set(
    "what is are the a an of and or in on to for me my this that case law legal act section article tell explain about under which can should i how do does apply applicable based uploaded documents find give information please related provision provisions".split()
)

SCHEDULE = re.compile(
    r"(?m)^[ \t]*(?:\d+\[\s*)?(?:THE[ \t]+)?(?:(?:FIRST|SECOND|THIRD|FOURTH|FIFTH|SIXTH|SEVENTH|EIGHTH|NINTH|TENTH|ELEVENTH|TWELFTH)[ \t]+SCHEDULE|SCHEDULE(?:[ \t]+[IVX0-9]+)?)[ \t]*[.\]]?[ \t]*$"
)

DISCLAIMER = (
    "Retrieved from the locally downloaded edition. "
    "Verify the original PDF, amendments, commencement, jurisdiction "
    "and case facts before relying on it. This is legal research, "
    "not a determination of liability."
)

def connection():
    conn = sqlite3.connect(
        DB.resolve().as_uri() + "?mode=ro", uri=True
    )
    conn.row_factory = sqlite3.Row
    return conn

def norm(text):
    return " ".join(re.findall(r"[a-z0-9]+", text.casefold()))

def pattern(act):
    return r"(?<!\w)(?:" + ALIASES[act] + r")(?!\w)"

def acts_in(question):
    return [
        act for act in ALIASES
        if re.search(pattern(act), question, re.I)
    ]

def parse(question):
    q = question.casefold()
    acts = acts_in(q)
    pairs = []
    inferred = False

    for act in acts:
        p = pattern(act)

        forward = (
            p + r"[ ,]*(?:(?:18|19|20)\d{2}\b[ ,]*)?"
            r"(?:" + MARK + r"\s*)?("
            + NUMBER + r")(?![a-z0-9])"
        )

        reverse = (
            r"(?:" + MARK + r"\s*)?\b("
            + NUMBER
            + r")\s*(?:of\s+(?:the\s+)?)?"
            + p
        )

        for regex in (forward, reverse):
            for m in re.finditer(regex, q):
                pairs.append(
                    (act, re.sub(r"\s+", "", m.group(1)).upper())
                )

    if len(acts) == 1:
        for m in re.finditer(
            r"\b" + MARK + r"\s+(" + NUMBER + r")(?![a-z0-9])",
            q
        ):
            pairs.append(
                (acts[0], re.sub(r"\s+", "", m.group(1)).upper())
            )

    if not acts:
        for m in re.finditer(
            r"\b(?:articles?|art\.?)\s+(" + NUMBER + r")(?![a-z0-9])",
            q
        ):
            pairs.append(
                ("Constitution", re.sub(r"\s+", "", m.group(1)).upper())
            )
            inferred = True

    return list(dict.fromkeys(pairs)), acts, inferred

def pos(row):
    return row["page_number"], row["char_offset"]

def scope(conn, filename):
    rows = conn.execute("""
        SELECT * FROM section_candidates
        WHERE filename=? AND number='1'
        ORDER BY page_number,char_offset
    """, (filename,)).fetchall()

    anchor = next(
        (r for r in rows if re.search(
            r"short title|name and territory|title and extent of operation",
            norm(r["heading"])
        )), None
    )

    if anchor is None and filename == "IPC.pdf":

        for page in conn.execute(
            "SELECT page_number,text FROM law_pages WHERE filename=? ORDER BY page_number",
            (filename,)
        ):

            m = re.search(
                r"(?im)^[ \t]*1\s*\.\s*Title\s+and\s+extent\s+of\s+operation\s+of\s+the\s+Code\s*\.\s*(?:\u2014|\u2013|--)\s*This\s+Act\s+shall\s+be\s+called",
                page["text"]
            )

            if m:
                anchor = {
                    "page_number": page["page_number"],
                    "char_offset": m.start()
                }
                break

    if anchor is None:
        return None

    start = pos(anchor)
    end = (10**9, 0)

    for row in conn.execute("""
        SELECT page_number,text FROM law_pages
        WHERE filename=? AND page_number>=?
        AND instr(text,'SCHEDULE')>0
        ORDER BY page_number
    """, (filename, start[0])):

        for m in SCHEDULE.finditer(row["text"]):
            point = (row["page_number"], m.start())

            if point > start:
                end = point
                break

        if end[0] != 10**9:
            break

    if filename == "Constitution.pdf":
        last = conn.execute("""
            SELECT * FROM section_candidates
            WHERE filename=? AND number='395'
            AND lower(heading) LIKE '%repeal%'
            ORDER BY page_number,char_offset LIMIT 1
        """, (filename,)).fetchone()

        if last and pos(last) > start:
            end = min(end, (last["page_number"]+1, 0))

    return start, end

def toc_match(conn, filename, row, bounds):
    pre = conn.execute("""
        SELECT text FROM law_pages
        WHERE filename=? AND page_number<?
        ORDER BY page_number
    """, (filename, bounds[0][0])).fetchall()

    phrase = norm(row["number"]+" "+row["heading"])

    return bool(re.search(
        r"(?<!\w)" + re.escape(phrase) + r"(?!\w)",
        norm(" ".join(r["text"] for r in pre))
    ))

def number_key(number):
    m = re.fullmatch(r"(\d+)([A-Z]*)", number)
    return (int(m.group(1)), m.group(2)) if m else (0, "")

def exact(conn, act, requested):

    filename = act + ".pdf"

    book = conn.execute(
        "SELECT * FROM law_books WHERE filename=?",
        (filename,)
    ).fetchone()

    if not book:
        return [], f"{act}: not indexed."

    base = requested.split("(")[0]

    rows = conn.execute("""
        SELECT * FROM section_candidates
        WHERE filename=? AND number=?
        ORDER BY page_number,char_offset
    """, (filename, base)).fetchall()

    if not rows:
        return [], f"{act} {requested}: no indexed heading located. Check the original statute directly."

    bounds = scope(conn, filename)

    if not bounds:
        return [], f"{act} {requested}: main provision boundary not confidently located. Check PDF."

    rows = [
        r for r in rows
        if bounds[0] <= pos(r) < bounds[1]
    ]

    if len(rows) > 1:
        matches = [
            r for r in rows
            if toc_match(conn, filename, r, bounds)
        ]

        if len(matches) == 1:
            rows = matches

    if len(rows) != 1:
        detail = "; ".join(
            f"PDF page {r['page_number']}: {r['heading']}"
            for r in rows[:6]
        )

        return [], (
            f"{act} {requested}: "
            + ("Ambiguous headings: " + detail if rows
               else "No main-provision heading found.")
            + " Check original PDF."
        )

    row = rows[0]
    start = pos(row)

    following = conn.execute("""
        SELECT * FROM section_candidates
        WHERE filename=?
        AND (page_number>? OR
        (page_number=? AND char_offset>?))
        ORDER BY page_number,char_offset
    """, (filename, start[0], start[0], start[1])).fetchall()

    nxt = next(
        (r for r in following
         if start < pos(r) < bounds[1]), None
    )

    end = (start[0]+1, 0)
    limited = True

    if nxt:
        a = number_key(base)
        b = number_key(nxt["number"])

        if a < b and b[0] <= a[0]+1:
            end = pos(nxt)
            limited = False

    end = min(end, bounds[1])
    remaining = 6500
    sources = []

    for p in conn.execute("""
        SELECT page_number,text FROM law_pages
        WHERE filename=? AND page_number BETWEEN ? AND ?
        ORDER BY page_number
    """, (filename, start[0], min(end[0], start[0]+4))):

        page = p["page_number"]
        left = start[1] if page == start[0] else 0
        right = end[1] if page == end[0] else len(p["text"])

        excerpt = p["text"][left:right].strip()

        if not excerpt:
            continue

        if len(excerpt) > remaining:
            limited = True

        excerpt = excerpt[:remaining]

        if not excerpt:
            break

        sources.append({
            "act": book["title"],
            "section": base,
            "filename": filename,
            "page_number": page,
            "source_reference": f"PDF page {page}",
            "source_url": book["source_url"],
            "source_type": "indexed PDF extract",
            "text": excerpt
        })

        remaining -= len(excerpt)

        if remaining <= 0:
            limited = True
            break

    if end[0] > start[0]+4:
        limited = True

    label = "Article" if act == "Constitution" else "Section"

    note = f"{book['title']} - {label} {base}: {row['heading']}."

    if requested != base:
        note += f" Requested subsection {requested}; showing the parent provision."

    note += " Extracted passage; check PDF boundaries and footnotes."

    if limited:
        note += " Passage may be incomplete."

    return sources, note

def topic(conn, question, acts):

    q = question.casefold()

    for act in acts:
        q = re.sub(pattern(act), " ", q)

    words = list(dict.fromkeys(
        w for w in re.findall(r"[a-z][a-z0-9]+", q)
        if w not in STOP
    ))[:10]

    if not words:
        return []

    terms = " AND ".join('"' + w + '"' for w in words)

    sql = """
        SELECT p.*,b.title,b.source_url,
        bm25(law_fts) AS rank
        FROM law_fts
        JOIN law_pages p ON p.id=law_fts.rowid
        JOIN law_books b ON b.filename=p.filename
        WHERE law_fts MATCH ?
    """

    params = [terms]

    if acts:
        sql += " AND p.filename IN (" + ",".join("?" for _ in acts) + ")"
        params.extend(a+".pdf" for a in acts)

    rows = conn.execute(
        sql + " ORDER BY rank LIMIT 100", params
    ).fetchall()

    if not rows and len(words) > 1:
        params[0] = " OR ".join('"' + w + '"' for w in words)

        rows = conn.execute(
            sql + " ORDER BY rank LIMIT 100", params
        ).fetchall()

    bounds_cache = {}
    ranked = []

    for row in rows:

        fn = row["filename"]

        if fn not in bounds_cache:
            bounds_cache[fn] = scope(conn, fn)

        bounds = bounds_cache[fn]

        if not bounds or not bounds[0][0] <= row["page_number"] <= bounds[1][0]:
            continue

        left = bounds[0][1] if row["page_number"] == bounds[0][0] else 0
        right = bounds[1][1] if row["page_number"] == bounds[1][0] else len(row["text"])

        body = row["text"][left:right]

        hits = sum(
            bool(re.search(r"\b" + re.escape(w) + r"\b", body, re.I))
            for w in words
        )

        if not hits:
            continue

        phrase_pattern = (
            r"\b" +
            r"(?:\s+(?:of|the|a|an|in|for|and)){0,3}\s+".join(
                map(re.escape, words)
            ) + r"\b"
        )

        h = conn.execute("""
            SELECT heading FROM section_candidates
            WHERE filename=? AND page_number=?
        """, (fn, row["page_number"])).fetchall()

        heading_hits = max([
            sum(w in norm(x["heading"]).split() for w in words)
            for x in h
        ] or [0])

        title_hits = sum(
            w in norm(row["title"]).split() for w in words
        )

        score = (
            hits,
            int(bool(re.search(phrase_pattern, body, re.I))),
            heading_hits,
            title_hits,
            -row["rank"]
        )

        m = re.search(phrase_pattern, body, re.I)

        if not m:
            m = re.search(
                r"\b(?:" + "|".join(map(re.escape, words)) + r")\b",
                body, re.I
            )

        at = m.start() if m else 0

        snippet = body[max(0, at-160):at+650].strip()

        ranked.append((score, {
            "act": row["title"],
            "filename": fn,
            "page_number": row["page_number"],
            "source_reference": f"PDF page {row['page_number']}",
            "source_url": row["source_url"],
            "text": snippet,
            "source_type": "keyword-ranked PDF excerpt"
        }))

    chosen = []
    counts = {}

    for _, s in sorted(ranked, key=lambda x:x[0], reverse=True):

        fn = s["filename"]

        if counts.get(fn, 0) >= 2:
            continue

        counts[fn] = counts.get(fn, 0)+1

        chosen.append(s)

        if len(chosen) == 5:
            break

    return chosen

def indexed_lookup(question, starter):

    original = starter(question)
    pairs, acts, inferred = parse(question)

    covered = set()

    for s in original.get("sources", []):
        for a in acts_in(s.get("act", "")):
            covered.add((a, s.get("section", "").upper()))

    if acts and re.search(
        r"\b(?:schedule|order|rule|paragraph)\s+(?:[0-9]+|[ivx]+|first|second|third)\b",
        question, re.I
    ):
        return {
            "question": question,
            "mode": "indexed_law",
            "status": "scope_limited",
            "answer": "Exact schedule, order, rule and paragraph lookup is not yet supported. Check the original PDF.",
            "sources": []
        }

    if (
        original.get("status") == "answered"
        and all(p in covered for p in pairs)
        and set(acts).issubset({a for a,_ in covered})
    ):
        return add_local_locations(original)

    if not pairs and re.search(
        r"\b(?:section|sec\.?)\s*\d|\bindian law\s+\d",
        question, re.I
    ):
        return {
            "question": question,
            "mode": "indexed_law",
            "status": "clarification_required",
            "answer": "Specify the Act and section. The same number can occur in different statutes.",
            "sources": []
        }

    try:
        with closing(connection()) as conn:

            sources = []
            notes = []
            missing = 0

            if inferred:
                notes.append("Assuming an Article of the Constitution of India.")

            if pairs:

                for act, num in pairs[:5]:
                    passages, note = exact(conn, act, num)
                    notes.append(note)

                    if not passages:
                        missing += 1

                    sources.extend(passages)

                if len(pairs) > 5:
                    notes.append("Only the first five requests were processed.")
                    missing += 1

                if re.search(
                    r"\b(?:equivalent|counterpart|corresponding|replaced by)\b",
                    question, re.I
                ):
                    notes.append("No additional statutory counterpart is inferred by number.")

            else:

                search_acts = acts
                if not acts and re.search(r"\bbreach\s+of\s+contract\b", question, re.I) and not re.search(r"\b(?:criminal|crime|fraud|cheating|trust|ipc|bns)\b", question, re.I):
                    search_acts = ["ContractAct", "SpecificReliefAct", "SaleOfGoodsAct"]
                    notes.append("Search focused on civil contract statutes; not a conclusion about legal applicability.")
                sources = topic(conn, question, search_acts)

                notes.append(
                    "Relevant statutory passages for research; "
                    "keyword similarity alone does not establish applicability."
                )

            for i, s in enumerate(sources, 1):
                s["citation_id"] = f"L{i}"

                notes.append(
                    f"[L{i}] {s['filename']} | "
                    f"{s['source_reference']}\n{s['text']}"
                )

            if not sources:
                notes.append(
                    "No sufficiently identified passage. "
                    "Try an exact Act and section, or review the PDF."
                )

            return {
                "question": question,
                "mode": "indexed_law",
                "status": ("partial" if missing else "retrieved") if sources else "not_found",
                "answer": "\n\n".join(notes+[DISCLAIMER]),
                "sources": sources
            }

    except sqlite3.Error:

        if original.get("status") == "answered":
            return original

        return {
            "question": question,
            "mode": "indexed_law",
            "status": "index_unavailable",
            "answer": "Legal index unavailable. Check legal_library/law_index.db.",
            "sources": []
        }

def health():
    with closing(connection()) as conn:
        return {
            t: conn.execute(
                f"SELECT COUNT(*) FROM {t}"
            ).fetchone()[0]
            for t in ("law_books","law_pages","section_candidates")
        }


def add_local_locations(answer):

    try:
        with closing(connection()) as conn:

            for source in answer.get("sources", []):

                acts = acts_in(source.get("act", ""))
                num = source.get("section")

                if len(acts) != 1 or not num:
                    continue

                pages, _ = exact(
                    conn,
                    acts[0],
                    num.upper()
                )

                if pages:
                    source["filename"] = pages[0]["filename"]
                    source["page_number"] = pages[0]["page_number"]
                    source["local_pdf_url"] = pages[0]["source_url"]

                    source["local_pdf_pages"] = list(
                        dict.fromkeys(
                            p["page_number"] for p in pages
                        )
                    )

                    source["local_reference_note"] = (
                        "Location of the indexed parent provision; "
                        "original paraphrase citation unchanged."
                    )

    except sqlite3.Error:
        pass

    return answer
