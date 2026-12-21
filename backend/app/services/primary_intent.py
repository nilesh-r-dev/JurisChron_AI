

import asyncio

import json

import logging

import re

import urllib.request



MODEL = "jurischron-general:v3"
BASE = "jurischron-general:v3"


LOG = logging.getLogger(__name__)





def response(status, answer, action="general_knowledge"):



    return {

        "mode": "auto",

        "action": action,

        "status": status,

        "answer": answer,

        "sources": [],

        "sections": []

    }





def ollama(prompt, classify=False):



    body = {

        "model": BASE if classify else MODEL,

        "prompt": prompt,

        "stream": False,

        "options": {

            "temperature": 0 if classify else 0.3,

            "num_predict": 80 if classify else 1100

        }

    }



    if classify:



        body["system"] = (

            "You classify user intent. "

            "Return only the requested JSON."

        )



        body["format"] = {

            "type": "object",

            "properties": {

                "intent": {

                    "type": "string",

                    "enum": [

                        "general",

                        "research",

                        "specialist",

                        "clarify"

                    ]

                }

            },

            "required": ["intent"],

            "additionalProperties": False

        }



    req = urllib.request.Request(

        "http://127.0.0.1:11434/api/generate",

        data=json.dumps(body).encode("utf-8"),

        headers={

            "Content-Type": "application/json"

        },

        method="POST"

    )



    opener = urllib.request.build_opener(

        urllib.request.ProxyHandler({})

    )



    with opener.open(req, timeout=180) as result:

        return json.load(result)["response"].strip()





async def before_chat(request):



    q = str(

        getattr(request, "question", "") or ""

    ).strip()



    if not q:

        return None



    normalized = re.sub(

        r"^(?:ok(?:ay|ey)?[, ]+)?(?:please\s+)?",

        "",

        q,

        flags=re.I

    ).strip(" ?!.")



    # Natural conversation and identity.



    if re.fullmatch(

        r"tell me about yourself|introduce yourself|"

        r"who are you|what are you|what is your name|"

        r"what can you do|what do you do",

        normalized,

        re.I

    ):



        return response(

            "ok",

            "I am JurisChron AI, your personal local AI assistant. "

            "I can answer general questions, explain programming "

            "and educational topics, analyze uploaded documents, "

            "research Indian laws and judgments, and assist with "

            "case preparation. How can I help you?",

            "conversation"

        )



    if re.fullmatch(

        r"what are you doing|how are you|hi|hello|hey|"

        r"good morning|good evening",

        normalized,

        re.I

    ):



        return response(

            "ok",

            "I am here and ready to help you! "

            "What would you like to discuss?",

            "conversation"

        )



    mode = str(

        getattr(request, "mode", "auto") or "auto"

    ).lower()



    if mode != "auto":

        return None



    # Preserve explicit statutory research.



    if re.search(

        r"\b(?:IPC|BNS|BNSS|BSA|CrPC|CPC|NI\s+Act)"

        r"\s*(?:section\s*)?\d+"

        r"|\b(?:section|article)\s+\d+\b"

        r"|\b(?:Indian Penal Code|Bharatiya Nyaya Sanhita)\b",

        q,

        re.I

    ):

        return None



    # Preserve judgments and PDF generation.



    if re.search(

        r"\b(?:generate|create|download|export|make)\b"

        r".*\b(?:pdf|case report)\b"

        r"|\b(?:find|search|explain|compare)\b.*\bjudgments?\b"

        r"|\bv(?:s)?\.\s",

        q,

        re.I

    ):

        return None



    # Preserve existing multilingual commands.



    if re.search(

        r"\b(?:speak|answer|reply|respond|switch|talk|translate)"

        r"\b.*\b(?:marathi|hindi|english)\b",

        q,

        re.I

    ):

        return None



    previous = str(

        getattr(request, "previous_question", "") or ""

    )[:1500]



    selected = bool(

        getattr(request, "case_id", None)

        or getattr(request, "compare_case_id", None)

    )



    # Preserve selected-document research.



    if selected and re.search(

        r"\b(?:my case|this case|this document|uploaded|"

        r"my document|case evidence|petitioner|respondent)\b",

        q,

        re.I

    ):

        return None



    if previous and re.fullmatch(

        r"(?:what (?:was|is) the final decision|"

        r"explain this judgment|what was the punishment|"

        r"what about the punishment)[?!. ]*",

        q,

        re.I

    ):

        return None



    context = json.dumps({

        "question": q,

        "previous_question": previous,

        "selected_case": selected

    }, ensure_ascii=False)



    prompt = (

        "Classify the current question by its actual purpose.\n"



        "general: everyday knowledge, conversation, "

        "creative writing, coding, mathematics, science, "

        "education and independent nonlegal questions.\n"



        "research: clearly asks about law, a legal scenario, "

        "a judgment, stored case documents, evidence "

        "or legal research tools.\n"



        "specialist: nonlegal high-stakes personal advice "

        "or live information requiring verification.\n"



        "clarify: context is insufficient.\n"



        "Do not search laws simply because ordinary words "

        "also occur in legal documents.\n"



        "A selected case does not make every question legal.\n"



        "Understand informal wording and spelling mistakes.\n"



        "Use previous questions only for genuine follow-ups.\n"



        "Return JSON with the key intent.\n"



        "User data:\n" + context

    )



    try:



        raw = await asyncio.to_thread(

            ollama,

            prompt,

            True

        )



        intent = json.loads(raw)["intent"]



    except Exception:



        LOG.exception("Intent detection failed")



        return response(

            "unavailable",

            "The local model could not understand the question. "

            "Please check Ollama and try again."

        )



    if intent == "research":

        return None



    if intent == "specialist":



        return response(

            "research_only",

            "This question requires reliable specialist "

            "or current information. My offline model cannot "

            "independently verify it."

        )



    if intent != "general":



        return response(

            "clarification_required",

            "Could you clarify which topic or document "

            "you would like me to explain?"

        )



    # Reuse existing reviewed correction memory.



    try:



        from backend.app.services.feedback_learning import (

            recall_correction

        )



        learned = await asyncio.to_thread(

            recall_correction,

            request,

            q

        )



        if learned is not None:

            return learned



    except Exception:

        LOG.debug(

            "Correction memory unavailable",

            exc_info=True

        )



    # Generate the general knowledge answer.



    try:



        answer = await asyncio.to_thread(

            ollama,

            "Answer the current question directly. "

            "Use the previous question only if relevant.\n"

            + context

        )



        if not answer:

            raise ValueError("Empty answer")



        return response(

            "ok",

            answer

            + "\n\nGeneral knowledge from the local model; "

              "not independently verified."

        )



    except Exception:



        LOG.exception("General model generation failed")



        return response(

            "unavailable",

            "The general model could not generate an answer. "

            "Please retry."

        )



# JC_V3_HISTORY

from backend.app.services.intelligence_v3 import with_history

_jc_v2_generate = ollama

def ollama(prompt, classify=False):
    return _jc_v2_generate(
        with_history(prompt),
        classify
    )


# JC_SOURCE_CASE_OVERVIEW_V1

from backend.app.services.case_record_overview import safe_case_answer

_previous_before_chat = before_chat


async def before_chat(request):

    case_answer = await safe_case_answer(request)

    if case_answer is not None:
        return case_answer

    return await _previous_before_chat(request)

# JC_LEARNING_STUDIO_CONNECT_V1
from backend.app.services.learning_runtime import learned_reply as _jc_learned_reply, mask_language as _jc_mask_language
_jc_before_learning = before_chat
async def before_chat(request):
    learned = await _jc_learned_reply(request)
    if learned is not None:
        return learned
    result = await _jc_before_learning(request)
    if isinstance(result, dict) and result.get('action') == 'general_knowledge':
        original = result.get('answer')
        if isinstance(original, str):
            filtered = _jc_mask_language(original)
            if filtered != original:
                result = dict(result, answer=filtered, display_language_filtered=True)
    return result
