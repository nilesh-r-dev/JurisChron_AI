


import json


import re


import logging





from contextlib import closing





from judgment_library.judgment_search import connection





log = logging.getLogger(__name__)


NL = chr(10)





def normalize(value):


    return " ".join(


        re.findall("[a-z0-9]+", str(value).lower())


    )





def words(value):


    return set(normalize(value).split()) - {


        "v", "vs", "versus", "the", "sri"


    }





def field(request, name, default=None):


    if isinstance(request, dict):


        return request.get(name, default)


    return getattr(request, name, default)





def reply(mode, status, answer, sources=None, **extra):


    return {


        "mode": mode,


        "status": status,


        "answer": answer,


        "sources": sources or [],


        "sections": [],


        **extra


    }





def catalog():


    with closing(connection()) as conn:


        conn.row_factory = __import__("sqlite3").Row


        return [


            dict(row) for row in conn.execute(


                "SELECT * FROM judgments ORDER BY title"


            )


        ]





def judgment_matches(question, records):


    query = words(question)





    return [


        item for item in records





        if (


            item["source_url"].lower() in question.lower()


            or (


                len(words(item["title"])) >= 2


                and words(item["title"]) <= query


            )


        )


    ]





def previous_judgments(previous, records):


    if not isinstance(previous, dict):


        return []





    by_id = {item["id"]: item for item in records}


    found = []





    def walk(value):


        if isinstance(value, dict):





            key = value.get("judgment_id")





            if key in by_id and key not in found:


                found.append(key)





            for child in value.values():


                walk(child)





        elif isinstance(value, list):


            for child in value:


                walk(child)





    walk(previous)





    if not found:


        found = [


            item["id"]


            for item in judgment_matches(


                str(previous.get("answer", "")),


                records


            )


        ]





    return [by_id[key] for key in found]





def load_pages(judgment_id):





    with closing(connection()) as conn:





        rows = conn.execute(


            """


            SELECT page_number, body


            FROM pages


            WHERE judgment_id=?


            ORDER BY CAST(page_number AS INTEGER)


            """,


            (judgment_id,)


        ).fetchall()





    return {


        int(number): " ".join(text.split())


        for number, text in rows


        if text and text.strip()


    }





def generate(prompt):


    from backend.app.services.ollama_service import generate_response


    return generate_response(prompt)





def select_pages(pages, question):





    numbers = sorted(pages)





    selected = set(numbers[:3] + numbers[-3:])





    terms = words(question) - {


        "tell", "me", "what", "happened",


        "here", "explain", "this", "case"


    }





    signals = [


        "we hold",


        "we find",


        "court held",


        "therefore",


        "appeal is",


        "accordingly",


        "presumption",


        "findings",


        "conclusion"


    ]





    def score(number):





        text = pages[number].lower()





        return (


            sum(text.count(term) for term in signals)


            + 2 * len(terms & words(text))


        )





    remaining = [


        number for number in numbers


        if number not in selected


    ]





    selected.update(


        sorted(remaining, key=score, reverse=True)[:3]


    )





    return sorted(selected)





def _summary_evidence(pages):



    numbers = sorted(pages)



    if not numbers:

        return []



    candidates = []



    for page in numbers:



        body = pages[page]



        sentences = re.split(

            "(?<=[.!?]) +(?=[A-Z0-9])",

            body

        )



        for i, sentence in enumerate(sentences):



            quote = sentence.strip()



            if len(quote) < 45:

                continue



            if len(quote) < 180 and i + 1 < len(sentences):



                joined = quote + " " + sentences[i + 1]



                if len(joined) <= 750:

                    quote = joined



            if len(quote) > 750:



                quote = quote[:750].rsplit(" ", 1)[0]



            if quote not in body:

                continue



            candidates.append((page, quote))



    used = set()

    result = []



    def choose(heading, pool, signals, limit=2):



        ranked = []



        for page, quote in pool:



            if quote in used:

                continue



            text = quote.lower()



            score = sum(

                weight for phrase, weight in signals

                if phrase in text

            )



            if score > 0:

                ranked.append((score, page, quote))



        ranked.sort(

            key=lambda row: (row[0], row[1]),

            reverse=True

        )



        for _, page, quote in ranked[:limit]:



            if quote in used:

                continue



            used.add(quote)



            result.append({

                "heading": heading,

                "page": page,

                "quote": quote

            })



    early = [

        row for row in candidates

        if row[0] <= numbers[min(5, len(numbers)-1)]

    ]



    middle = [

        row for row in candidates

        if row[0] >= numbers[len(numbers)//2]

    ]



    final_pages = [

        row for row in candidates

        if row[0] in numbers[-5:]

    ]



    choose(

        "Case background",

        early,

        [

            ("case of the appellant", 10),

            ("case of the complainant", 10),

            ("facts of the case", 9),

            ("borrowed", 8),

            ("advanced a loan", 8),

            ("dishonoured", 7),

            ("complaint", 4),

            ("dispute", 4),

            ("instant appeal", 3),

            ("agreement", 3)

        ]

    )



    choose(

        "Legal issues",

        candidates,

        [

            ("question before", 10),

            ("issue for consideration", 10),

            ("question of law", 8),

            ("whether", 4),

            ("legal position", 5),

            ("statutory presumption", 5)

        ],

        limit=1

    )



    choose(

        "Court reasoning",

        middle,

        [

            ("applying the", 9),

            ("in the present case", 8),

            ("in the instant case", 8),

            ("successfully rebutted", 10),

            ("has been able", 6),

            ("we find", 8),

            ("we are of", 8),

            ("evidence adduced", 6),

            ("contradictory", 5),

            ("findings", 3)

        ],

        limit=3

    )



    order_pattern = re.compile(

        "(?:appeal|appeals|petition|petitions)"

        "[^.;]{0,110}"

        "(?:is|are|stands|stand|hereby)"

        "[^.;]{0,40}"

        "(?:dismissed|allowed|disposed of)",

        re.I

    )



    orders = [

        (page, quote)

        for page, quote in final_pages

        if order_pattern.search(quote)

    ]



    if orders:



        page, quote = orders[-1]



        result.append({

            "heading": "Final decision",

            "page": page,

            "quote": quote

        })



    if not result:



        for page, quote in candidates[:3]:



            result.append({

                "heading": "Judgment excerpts",

                "page": page,

                "quote": quote

            })



    return result[:8]



def explain_judgment(item, question):

    pages = load_pages(item["id"])

    if not pages:
        return reply(
            "judgment_detail",
            "not_found",
            "No readable judgment pages are available."
        )

    evidence = _summary_evidence(pages)

    q = normalize(question)

    final_only = q in {
        "what was the final decision",
        "what was the court decision",
        "what was the outcome",
        "what did the court decide",
        "final decision",
        "final order"
    }

    final_records = [
        x for x in evidence
        if x["heading"] == "Final decision"
    ]

    selected = []

    if final_only:

        selected = final_records

    else:

        loan_note = None

        # Conservative extraction for expressly described loans.
        for page in sorted(pages)[:6]:

            body = pages[page]
            lower = body.lower()

            match = re.search(
                "borrowed +(?P<amount>INR +[0-9][0-9,]*)"
                "[^.!?]{0,180}from the appellant",
                body,
                re.I
            )

            if not match:
                continue

            before = lower[
                max(0, match.start()-300):match.start()
            ]

            after = lower[match.end():]

            if not all(
                term in before
                for term in ["appellant", "respondent", "claims"]
            ):
                continue

            if not (
                "respondent issued a cheque" in after
                and "respondent failed to repay the loan" in after
            ):
                continue

            start = lower.rfind(
                "the appellant",
                max(0, match.start()-300),
                match.start()
            )

            if start < 0:
                continue

            repayment = lower.index(
                "respondent failed to repay the loan",
                match.end()
            )

            end = body.find(". ", repayment)

            if end < 0:
                end = len(body)
            else:
                end += 1

            quote = body[start:end].strip()

            appellant = "the appellant"
            respondent = "the respondent"

            names = re.split(
                " +(?:v[.]?|vs[.]?|versus) +",
                item["title"],
                maxsplit=1,
                flags=re.I
            )

            cover = normalize(pages[min(pages)])

            if len(names) == 2:

                if (
                    normalize(names[0]) + " appellant" in cover
                    and normalize(names[1]) + " respondent" in cover
                ):

                    appellant = names[0]
                    respondent = names[1]

            loan_note = {
                "heading": "Case background",
                "page": page,
                "quote": quote,
                "summary": (
                    "According to the appellant's allegation, "
                    + respondent + " borrowed "
                    + match.group("amount")
                    + " from " + appellant
                    + ". This is an allegation, not a court finding."
                )
            }

            break

        if loan_note:

            selected.append(loan_note)

        else:

            selected.extend(
                x for x in evidence
                if x["heading"] == "Case background"
            )

        # Locate legal context near the beginning of judgment.
        legal_context = None

        for phrase in [
            "offence punishable under section",
            "under section",
            "impugned judgment"
        ]:

            for page in sorted(pages)[:6]:

                body = pages[page]
                index = body.lower().find(phrase)

                if index < 0:
                    continue

                start = body.rfind(
                    ". ",
                    max(0, index-450),
                    index
                )

                start = (
                    start + 2 if start >= 0
                    else max(0, index-250)
                )

                end = body.find(
                    ". ",
                    index + len(phrase)
                )

                if end < 0 or end > index + 500:
                    end = min(len(body), index + 500)
                else:
                    end += 1

                quote = body[start:end].strip()

                legal_context = {
                    "heading": "Legal context",
                    "page": page,
                    "quote": quote
                }

                break

            if legal_context:
                break

        if legal_context:
            selected.append(legal_context)

        # Remove overlapping duplicate reasoning excerpts.
        reasoning = []

        for record in evidence:

            if record["heading"] != "Court reasoning":
                continue

            if any(
                record["quote"] in existing["quote"]
                or existing["quote"] in record["quote"]
                for existing in reasoning
            ):
                continue

            reasoning.append(record)

        selected.extend(reasoning)
        selected.extend(final_records)

    sources = []
    lines = [
        "## " + item["title"],
        "**Court:** Supreme Court of India",
        "**Judgment date:** " + item["date"]
    ]

    if not final_only:
        lines.append("**Topic:** " + item["topic"])

    heading = None

    for i, record in enumerate(selected, 1):

        page = record["page"]
        quote = record["quote"]

        if quote not in pages.get(page, ""):
            continue

        citation = "J" + str(i)

        sources.append({
            "citation_id": citation,
            "title": item["title"],
            "filename": item["id"] + ".pdf",
            "page_number": page,
            "source_reference": "PDF page " + str(page),
            "source_url": (
                item["source_url"] + "#page=" + str(page)
            ),
            "text": quote
        })

        if record["heading"] != heading:

            heading = record["heading"]

            lines.append("### " + heading)

        if record.get("summary"):

            lines.append(
                record["summary"] + " [" + citation + "]"
            )

        else:

            lines.append(
                quote + " [" + citation + "]"
            )

    if not final_records:

        lines.append(
            "### Final decision" + NL
            + "The final order could not be confidently "
            + "identified. Review the original judgment."
        )

    lines.append(
        "[Read original judgment]("
        + item["source_url"] + ")"
    )

    lines.append(
        "Source-first legal research. Original excerpts "
        "are preserved. Legal interpretation and subsequent "
        "developments require independent verification."
    )

    return reply(
        "judgment_detail",
        "ok" if final_records and sources else "partial",
        (NL + NL).join(lines),
        sources,
        judgment_id=item["id"],
        action="judgment_analysis",
        effective_question=item["title"] + " - " + question,
        explanation_status="source_first",
        verification={
            "status": "citation_links_checked",
            "semantic_accuracy_verified": False,
            "final_order_excerpt_found": bool(final_records),
            "source_count": len(sources),
            "final_decision_only": final_only,
            "factual_claims_policy": "source_first"
        }
    )



def route_special(request, previous=None):





    # JURISCHRON_LANGUAGE_CONTROL
    from backend.app.services.language_control import language_reply, resume_context
    _language_result = language_reply(request, previous)
    if _language_result is not None:
        return _language_result
    previous = resume_context(previous)
    question = str(


        field(request, "question", "") or ""


    ).strip()





    q = normalize(question)





    mode = field(request, "mode", "auto") or "auto"





    if mode not in ("auto", "judgments"):


        return None





    if q in {


        "ollama is running",


        "ollama working",


        "ollama is working",


        "backend is running",


        "frontend is running",


        "it is working",


        "its working",


        "thank you",


        "thanks",


        "ok",


        "okay"


    }:





        return reply(


            "auto",


            "ok",


            "Understood. Thanks for the update. "


            "How can I help you next?",


            action="conversation"


        )





    followup = q in {


        "tell me what happened here",


        "tell me what happened",


        "what happened here",


        "what happened",


        "explain this",


        "explain it",


        "explain this judgment",


        "explain this case",


        "what was the final decision",


        "what was the court decision",


        "what was the outcome",


        "summarize this judgment",


        "explain in detail"


    }





    previous_mode = (


        previous.get("mode")


        if isinstance(previous, dict)


        else None


    )





    try:


        records = catalog()


    except Exception:


        log.exception("Judgment catalog unavailable")


        return None





    matches = judgment_matches(question, records)





    if matches and not (


        q.startswith("find similar")


        or q.startswith("search for")


    ):





        if len(matches) == 1:


            return explain_judgment(matches[0], question)





        return reply(


            "judgments",


            "clarification_required",


            "Which judgment should I explain?" + NL


            + NL.join("- " + x["title"] for x in matches)


        )





    if followup and previous_mode in {


        "judgments",


        "judgment_detail"


    }:





        candidates = previous_judgments(previous, records)





        if len(candidates) == 1:





            return explain_judgment(


                candidates[0], question


            )





        if candidates:





            return reply(


                "judgments",


                "clarification_required",


                "Please select one judgment:" + NL


                + NL.join(


                    "- " + x["title"] for x in candidates


                )


            )





        return reply(


            "judgments",


            "clarification_required",


            "Please provide the judgment title or official URL."


        )





    if (


        followup


        and not previous


        and not field(request, "case_id")


        and not field(request, "previous_question")


    ):





        return reply(


            "auto",


            "clarification_required",


            "Which case, judgment or previous topic "


            "would you like me to explain?"


        )





    return None


