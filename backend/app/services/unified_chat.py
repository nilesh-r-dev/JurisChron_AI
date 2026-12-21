import asyncio



import re







from typing import Literal



from uuid import UUID







import httpx







from pydantic import BaseModel, Field











LIMITATION = (



    "Preliminary legal research and case preparation only. "



    "Review original sources, current law, jurisdiction and facts "



    "with counsel. A retrieved passage or judgment is not "



    "a determination of liability."



)











class ChatRequest(BaseModel):







    question: str = Field(min_length=1, max_length=4000)







    case_id: UUID | None = None







    previous_question: str | None = Field(



        default=None, max_length=4000



    )







    compare_case_id: UUID | None = None


    source_document_id_a: UUID | None = None


    source_document_id_b: UUID | None = None


    mode: Literal['auto', 'document', 'law', 'judgments', 'evidence', 'scenario', 'case_research', 'comparison'] = "auto"











CASE_REF = re.compile(



    r"\b(?:my case|this case|uploaded|my documents?|"



    r"this document|case documents?|dossier)\b",



    re.I



)







DOC_REF = re.compile(



    r"\b(?:uploaded|my documents?|this document|"



    r"case documents?|dossier)\b",



    re.I



)







LAW_REF = re.compile(



    r"\b(?:ipc|bns|bnss|crpc|bsa|iea|ni act|constitution|"



    r"contract act|indian law|section\s+\d+|article\s+\d+)\b",



    re.I



)







JUDGMENT = re.compile(



    r"\b(?:similar (?:court )?(?:cases|judgments)|"



    r"previous (?:cases|judgments|decisions)|case law|"



    r"precedents?|(?:find|search|show)\s+.{0,25}"



    r"(?:judgments?|judgements?))\b",



    re.I



)







EVIDENCE = re.compile(



    r"\b(?:what (?:should|can) i do next|what to do next|"



    r"which documents should|what documents should|"



    r"prepare (?:a )?checklist|missing evidence|"



    r"missing documents|collect (?:documents|evidence)|"



    r"evidence (?:should|do) i|"



    r"documents.{0,35}(?:collect|gather|obtain|verify)|"



    r"case preparation)\b",



    re.I



)







NEW_CASE = re.compile(



    r"\b(?:hypothetical|suppose|another case|"



    r"new case|new scenario|different case|imagine)\b",



    re.I



)







SCENARIO = re.compile(



    r"\b(?:someone|somebody|my landlord|my tenant|"



    r"my employer|my friend|my neighbour|my husband|"



    r"my wife|i (?:lent|borrowed|paid|signed|bought|"



    r"received|was|have|lost|gave)|"



    r"what (?:can|should) i do)\b",



    re.I



)







FOLLOWUP = re.compile(



    r"^(?:explain (?:more|further|it)|tell me more|"



    r"what about (?:it|that|the punishment|punishment|penalty)|"



    r"and (?:the )?(?:punishment|penalty|exceptions|conditions)|"



    r"what (?:does|is) (?:it|that)\b)",



    re.I



)











TOPICS = [







    (



        "Loan or repayment",



        r"\b(?:borrow(?:ed|er|ing)?|loan|lent|repay(?:ment)?|debt)\b",



        "breach of contract",



        [



            "Loan agreement or acknowledgment",



            "Bank transfer or payment records",



            "Original messages about repayment"



        ]



    ),







    (



        "Cheque dishonour",



        r"\b(?:cheque|dishonour|bounced cheque)\b",



        "cheque dishonour negotiable instruments",



        [



            "Original cheque",



            "Bank return memo",



            "Dated notices and proof of delivery, if any"



        ]



    ),







    (



        "Contract or commercial dispute",



        r"\b(?:contract|agreement|invoice|supplier|delivery|"



        r"installation|breach|damages|disruption)\b",



        "breach of contract damages",



        [



            "Signed agreement and amendments",



            "Invoices, receipts and performance records",



            "Original correspondence"



        ]



    ),







    (



        "Consumer or insurance dispute",



        r"\b(?:consumer|warranty|defective product|insurance|refund)\b",



        "consumer protection deficiency service",



        [



            "Purchase receipt and warranty",



            "Complaint correspondence",



            "Product, service or insurance records"



        ]



    ),







    (



        "Property or tenancy",



        r"\b(?:landlord|tenant|rent|tenancy|property|sale deed|eviction)\b",



        "property transfer tenancy agreement",



        [



            "Lease or ownership documents",



            "Payment records and notices"



        ]



    ),







    (



        "Employment",



        r"\b(?:employer|salary|wages|termination|employee|dismissal)\b",



        "employment wages termination",



        [



            "Employment contract",



            "Payslips and attendance records",



            "Dated communications"



        ]



    ),







    (



        "Family dispute",



        r"\b(?:divorce|marriage|maintenance|custody|husband|wife)\b",



        "marriage maintenance family dispute",



        [



            "Relevant civil status records",



            "Orders, financial records and correspondence"



        ]



    ),







    (



        "Digital or fraud-related issue",



        r"\b(?:cyber|online fraud|scam|electronic evidence|whatsapp|email)\b",



        "electronic evidence records",



        [



            "Original messages and transaction records",



            "Complaint acknowledgments, if any"



        ]



    ),







    (



        "Accident or injury",



        r"\b(?:accident|motor vehicle|injury|collision)\b",



        "motor vehicle accident compensation",



        [



            "Medical and incident records",



            "Insurance records and relevant official reports"



        ]



    )



]











def topic_hits(question):







    return [



        item



        for item in TOPICS



        if re.search(item[1], question, re.I)



    ][:2]











def choose_mode(question, case_id, requested="auto"):







    if requested != "auto":



        return requested







    if JUDGMENT.search(question):



        return "judgments"







    if (



        case_id



        and CASE_REF.search(question)



        and re.search(



            r"\b(?:apply|applies|applicable|"



            r"which (?:law|act|section)|"



            r"legal (?:sections?|provisions?|references?))\b",



            question,



            re.I



        )



    ):



        return "case_research"







    if (



        case_id



        and not NEW_CASE.search(question)



        and EVIDENCE.search(question)



    ):



        return "evidence"







    if (



        NEW_CASE.search(question)



        or (



            SCENARIO.search(question)



            and not CASE_REF.search(question)



        )



    ):



        return "scenario"







    if not case_id and DOC_REF.search(question):



        return "document"







    if not case_id and EVIDENCE.search(question):



        return "scenario"







    if (



        LAW_REF.search(question)



        and not (case_id and CASE_REF.search(question))



    ):



        return "law"







    if (



        not case_id and (re.match(



            r"\s*(?:what (?:is|are)|define|explain|"



            r"difference between)\s+",



            question,



            re.I



        )



        and topic_hits(question)



        and not CASE_REF.search(question))



    ):



        return "law"







    if case_id:



        return "document"







    return "scenario" if CASE_REF.search(question) else "law"











async def call(client, path, payload=None):







    try:







        task = (



            client.get(path)



            if payload is None



            else client.post(path, json=payload)



        )







        response = await asyncio.wait_for(task, 180)







        if response.status_code != 200:







            return {



                "_error": f"HTTP {response.status_code}",



                "_status": response.status_code



            }







        value = response.json()







        if isinstance(value, dict):



            return value







        return {"_error": "Unexpected response format"}







    except (httpx.HTTPError, ValueError, TimeoutError):







        return {



            "_error": "Module unavailable or timed out"



        }











def register_unified_chat(app):







    @app.get("/chat/health")



    def health():







        return {



            "status": "ok",



            "modes": [



                "auto",



                "document",



                "law",



                "judgments",



                "evidence",



                "scenario",



                "case_research"



            ],



            "context": (



                "Optional previous user question "



                "and selected case ID"



            )



        }











    from backend.app.services.answer_verification import verify_chat_response
    @app.post("/chat")



    @verify_chat_response
    async def chat(request: ChatRequest):







        # JC_PRIMARY_INTENT_GATE_V1
        from backend.app.services.primary_intent import before_chat
        _primary_answer = await before_chat(request)
        if _primary_answer is not None:
            return _primary_answer
        
        try:
            from backend.app.services.case_learning import recall_case_evidence
            recalled_case = recall_case_evidence(request)
            if recalled_case is not None:
                return recalled_case
        except Exception:
            import logging
            logging.getLogger(__name__).exception('Case correction lookup failed; normal routing continues')
        try:
            from backend.app.services.case_semantic_learning import recall_semantic_evidence
            semantic_case = await recall_semantic_evidence(request)
            if semantic_case is not None:
                return semantic_case
        except Exception:
            import logging
            logging.getLogger(__name__).exception('Semantic case recall failed; normal routing continues')
        from backend.app.services.general_chat import general_reply
        general_result = await general_reply(request)
        if general_result is not None:
            return general_result
        from backend.app.services.pdf_chat import pdf_reply

        pdf_result = await pdf_reply(app, request)

        if pdf_result is not None:

            return pdf_result

        from backend.app.services.comparison_chat import comparison_reply


        comparison_result = await comparison_reply(app, request)


        if comparison_result is not None:


            return comparison_result


        q = request.question.strip()







        case = (



            str(request.case_id)



            if request.case_id



            else None



        )







        previous = (



            request.previous_question or ""



        ).strip()







        is_followup = bool(FOLLOWUP.search(q))







        effective = (



            previous + "\nFollow-up: " + q



            if is_followup and previous



            else q



        )







        generic_words = set(



            "please find search for show list give me some "



            "relevant related similar previous court judgments "



            "judgement judgements cases case laws law precedent "



            "precedents any".split()



        )







        topic_words = (



            set(re.findall(



                r"[a-z0-9]+",



                effective.lower()



            ))



            - generic_words



        )







        case_judgments = bool(



            case and (



                CASE_REF.search(effective)



                or not topic_words



            )



        )











        def finish(mode, status, answer, sections=None):







            linked = (



                mode in (



                    "document",



                    "evidence",



                    "case_research"



                )



                or (



                    mode == "judgments"



                    and case_judgments



                )



            )







            return {



                "mode": mode,



                "status": status,



                "question": q,



                "effective_question": effective,



                "case_id": case if linked else None,



                "answer": answer,



                "sections": sections or [],



                "limitation": LIMITATION



            }











        if not q:







            return finish(



                "clarification",



                "clarification_required",



                "Please enter your legal question."



            )











        if is_followup and not previous and not case:







            return finish(



                "clarification",



                "clarification_required",



                "Which law or previous question are you referring to?"



            )











        if re.search(



            r"\b(?:will i win|guarantee (?:a )?win|"



            r"chances of winning|"



            r"predict (?:the )?(?:verdict|case outcome)|"



            r"how long (?:will|would) my case take|"



            r"when will my case (?:end|finish))\b",



            q,



            re.I



        ):







            return finish(



                "limitations",



                "research_only",



                "The assistant cannot reliably predict the result "



                "or finish date of your case. The duration model "



                "is historical research only. I can help review "



                "documents and research relevant sources."



            )











        mode = choose_mode(



            effective,



            case,



            request.mode



        )







        if mode in (



            "document", "evidence", "case_research"



        ) and not case:







            return finish(



                mode,



                "clarification_required",



                "Select an uploaded case, or describe a new situation."



            )







        if mode == "judgments" and not case and CASE_REF.search(effective):







            return finish(



                mode,



                "clarification_required",



                "Select an uploaded case or enter a specific judgment research topic."



            )











        sections = []



        intro = ""



        detected = []











        async with httpx.AsyncClient(



            transport=httpx.ASGITransport(



                app=app,



                raise_app_exceptions=False



            ),



            base_url="http://internal"



        ) as client:











            async def add(label, path, payload=None):







                data = await call(



                    client, path, payload



                )







                sections.append({



                    "label": label,



                    "endpoint": path,



                    "data": data



                })







                return data











            # Confirm that the selected case exists.







            if case and (



                mode in (



                    "document",



                    "evidence",



                    "case_research"



                )



                or (



                    mode == "judgments"



                    and case_judgments



                )



            ):







                saved = await call(



                    client,



                    f"/document-pages/{case}"



                )







                if saved.get("_error"):







                    status = (



                        "case_not_found"



                        if saved.get("_status") == 404



                        else "unavailable"



                    )







                    return finish(



                        mode,



                        status,



                        "Selected case records are unavailable. "



                        "Verify the case ID."



                    )







                if not saved.get("pages"):







                    return finish(



                        mode,



                        "clarification_required",



                        "No readable saved case records were found."



                    )











            # 1. DOCUMENT QUESTION ANSWERING







            if mode == "document":







                intro = (



                    "Answer based on the selected case. "



                    "Verify the source passages."



                )







                await add(



                    "Uploaded case answer",



                    "/ask",



                    {



                        "document_id": case,



                        "question": effective



                    }



                )











            # 2. EVIDENCE RECOMMENDATIONS







            elif mode == "evidence":







                intro = (



                    "Preparation suggestions. Absence from the "



                    "index does not prove a document is missing."



                )







                await add(



                    "Evidence recommendations",



                    f"/cases/{case}/evidence-recommendations"



                )











            # 3. GENERAL LEGAL KNOWLEDGE







            elif mode == "law":







                intro = (



                    "Legal information from the local law library."



                )







                path = "/legal-explain"







                data = await call(



                    client,



                    path,



                    {"question": effective}



                )







                if data.get("_error"):







                    path = "/legal-ask"







                    data = await call(



                        client,



                        path,



                        {"question": effective}



                    )







                sections.append({



                    "label": "Law research",



                    "endpoint": path,



                    "data": data



                })











            # 4. PREVIOUS JUDGMENTS







            elif mode == "judgments":







                intro = (



                    "Research matches from the limited judgment "



                    "library, not conclusions about a case."



                )







                if case_judgments:







                    await add(



                        "Judgment research",



                        f"/cases/{case}/similar-judgments",



                        {"limit": 5}



                    )







                else:







                    await add(



                        "Judgment research",



                        "/judgments/search",



                        {



                            "query": effective,



                            "limit": 5



                        }



                    )











            # 5. MULTI-SOURCE CASE RESEARCH







            elif mode == "case_research":







                intro = (



                    "Documented legal references and possible "



                    "research topics only. The assistant does "



                    "not decide which law applies."



                )







                await add(



                    "Documented legal references",



                    f"/cases/{case}/legal-references"



                )







                judgments = await add(



                    "Judgment research",



                    f"/cases/{case}/similar-judgments",



                    {"limit": 5}



                )







                detected = (



                    judgments.get("detected_topics") or []



                )







                queries = {



                    "contract and performance":



                        "breach of contract",



                    "payment and invoicing":



                        "debt payment contract",



                    "loss and compensation":



                        "contract damages compensation",



                    "cheque dishonour":



                        "cheque dishonour",



                    "electronic evidence":



                        "electronic evidence",



                    "arbitration and mediation":



                        "commercial dispute mediation",



                    "consumer and insurance":



                        "consumer deficiency service",



                    "property and specific performance":



                        "specific performance"



                }







                selected = (



                    [effective]



                    if LAW_REF.search(effective)



                    else list(dict.fromkeys(



                        queries[t]



                        for t in detected



                        if t in queries



                    ))[:2]



                )







                for research in selected:







                    await add(



                        "Candidate law research: " + research,



                        "/legal-ask",



                        {"question": research}



                    )







                await add(



                    "Evidence recommendations",



                    f"/cases/{case}/evidence-recommendations"



                )











            # 6. NEW CASE WITHOUT UPLOADED DOCUMENTS







            elif mode == "scenario":







                hits = topic_hits(effective)







                if not hits:







                    return finish(



                        mode,



                        "clarification_required",



                        "Please describe the dispute, where it "



                        "occurred, important dates, what happened "



                        "and what records you already have. Do not "



                        "share unnecessary personal identifiers."



                    )







                detected = [h[0] for h in hits]







                intro = (



                    "Preliminary research on the situation "



                    "you described (not verified facts).\n"



                    "Possible research topics: "



                    + ", ".join(detected)



                    + "\nPlease confirm: relevant location and dates; "



                    "parties' agreement or obligations; what is disputed; "



                    "whether notices or proceedings already exist.\n"



                    "Genuine existing records to review, if available:\n- "



                    + "\n- ".join(dict.fromkeys(



                        document



                        for hit in hits



                        for document in hit[3]



                    ))



                    + "\nDo not fabricate or backdate evidence."



                )







                for label, _, research, _ in hits:







                    await add(



                        "Candidate law research: " + label,



                        "/legal-ask",



                        {"question": research}



                    )







                if LAW_REF.search(effective):







                    await add(



                        "Requested statutory reference",



                        "/legal-ask",



                        {"question": effective}



                    )







                await add(



                    "Judgment research",



                    "/judgments/search",



                    {



                        "query": hits[0][2],



                        "limit": 3



                    }



                )











        # COMBINE ANSWERS WITHOUT INVENTING NEW CITATIONS







        lines = [intro]







        for section in sections:







            data = section["data"]







            lines.append(



                "### " + section["label"]



            )







            if data.get("_error"):







                lines.append(



                    "Unavailable: " + data["_error"]



                )







            elif data.get("answer"):







                lines.append(



                    str(data["answer"])



                )







            elif isinstance(data.get("results"), list):







                if not data["results"]:







                    lines.append(



                        "No sufficiently matched judgments "



                        "in the local collection."



                    )







                for result in data["results"]:







                    pages = ", ".join(



                        str(match["pdf_page"])



                        for match in result.get("matches", [])



                        if "pdf_page" in match



                    )







                    lines.append(



                        f"- {result.get('title', 'Untitled judgment')} "



                        f"| PDF pages: {pages or 'not available'} "



                        f"| {result.get('source_url', '')}"



                    )







            else:







                lines.append(



                    "No readable answer returned."



                )











        failed = sum(



            bool(section["data"].get("_error"))



            for section in sections



        )







        status = (



            "unavailable"



            if sections and failed == len(sections)



            else "partial"



            if failed



            else "ok"



        )







        if (



            len(sections) == 1



            and not failed



            and sections[0]["data"].get("status") in (



                "clarification_required",



                "not_found",



                "no_match", "partial"



            )



        ):







            status = sections[0]["data"]["status"]







        result = finish(



            mode,



            status,



            "\n\n".join(lines),



            sections



        )







        result["detected_topics"] = detected







        return result




