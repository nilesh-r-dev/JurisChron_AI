

import re

import asyncio



from backend.app.services.ollama_service import generate_response



LEGAL = re.compile(

    r"\b(?:law|legal|legislation|statute|section|article|constitution|ipc|bns|bnss|bsa|crpc|cpc|fir|court|judgment|judge|tribunal|case|lawsuit|petition(?:er)?|respondent|lawyer|advocate|bail|police|offence|offense|crime|fraud|cheating|theft|stolen|contract|agreement|breach|dispute|damages|invoice|payment|loan|debts?|evidence|documents?|pdf|report|uploaded|compare|hearing)\b",

    re.I

)



HIGH_STAKES = re.compile(

    r"\b(?:medicines?|medication|dosage|diagnos(?:is|e)|symptom|treatment|invest(?:ment|ing)?|stocks?|financial advice|tax advice|emergency|weapon|explosive|self.harm|suicide)\b",

    re.I

)



GENERAL = re.compile(

    r"\b(?:python|programming|javascript|java|html|css|sql|database|algorithm|computer|software|machine learning|deep learning|artificial intelligence|neural network|data science|photosynthesis|gravity|physics|chemistry|biology|mathematics|arithmetic|algebra|geometry|planet|solar system|earth|sun|moon|capital of|geography|history of|Einstein|water cycle|electricity|internet|networking|operating system|binary|english grammar|translation|translate|synonym|antonym|word meaning)\b",

    re.I

)



LIVE = re.compile(

    r"\b(?:today|latest|breaking news|live score|weather forecast|current president|current prime minister|current price|right now|this year)\b",

    re.I

)



def choose_general(request):



    question = str(

        getattr(request, "question", "") or ""

    ).strip()



    explicit = re.match(

        r"^(?:general(?: knowledge)?(?: question)?\s*:)\s*(.+)$",

        question,

        re.I | re.S

    )



    q = (

        explicit.group(1).strip()

        if explicit else question

    )



    if not q or LEGAL.search(q):

        return None



    if explicit:

        return q



    if str(

        getattr(request, "mode", "auto") or "auto"

    ) != "auto":

        return None



    if (

        getattr(request, "case_id", None)

        or getattr(request, "compare_case_id", None)

    ):

        return None



    if GENERAL.search(q):

        return q



    if re.fullmatch(

        r"(?:hi|hello|hey|good morning|good evening|thanks|thank you)[!. ]*",

        q,

        re.I

    ):

        return q



    if re.fullmatch(

        r"(?:what is\s+|calculate\s+)?[\d\s.()+*/%\-]+[?]?",

        q,

        re.I

    ):

        return q



    return None



async def general_reply(request):



    # JURISCHRON_INTENT_REPAIR
    from backend.app.services.intent_repair import route_special
    import asyncio as _intent_asyncio
    _special = await _intent_asyncio.to_thread(route_special, request)
    if _special is not None:
        return _special
    question = choose_general(request)



    if question is None:

        return None



    def result(status, answer):



        return {

            "mode": "auto",

            "action": "general_knowledge",

            "status": status,

            "answer": answer,

            "sections": [],

            "sources": []

        }



    if LIVE.search(question):



        return result(

            "research_only",

            "My offline model cannot verify live or current "

            "information. Please check a recent reliable source."

        )



    if HIGH_STAKES.search(question):



        return result(

            "research_only",

            "This question may require verified specialist "

            "or current information. My offline model cannot "

            "provide reliable personal advice."

        )



    prompt = (

        "You are a local educational assistant.\n"

        "Answer the question directly in simple language.\n"

        "Use examples when helpful.\n"

        "Do not invent facts, sources or citations.\n"

        "If uncertain, say so.\n"

        "Do not give personalized legal, medical, financial "

        "or safety-critical advice.\n"

        "Do not claim live internet access.\n"

        "Do not pretend to access uploaded records or other chats.\n\n"

        "Question: " + question

    )



    try:



        try:
            from backend.app.services.feedback_learning import recall_correction
            feedback_question = str(getattr(request, 'question', '') or '').strip()
            if str(getattr(request, 'mode', 'auto') or 'auto') == 'auto':
                learned = recall_correction(request, feedback_question)
                if learned is not None:
                    return learned
        except Exception:
            import logging
            logging.getLogger(__name__).exception('Feedback lookup failed; continuing normal generation')
        answer = await asyncio.to_thread(

            generate_response,

            prompt

        )



        if not isinstance(answer, str) or not answer.strip():

            raise ValueError("Empty response")



        return result(

            "ok",

            answer.strip()

            + "\n\nGeneral knowledge from the local model; "

              "not verified against case documents or live sources."

        )



    except Exception:



        import logging
        logging.getLogger(__name__).exception('General answer generation failed')
        return result(

            "unavailable",

            "General knowledge model unavailable. "

            "Check that Ollama and its generation model are running."

        )

