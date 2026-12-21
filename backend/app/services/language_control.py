
import re


def unicode_text(numbers):
    return "".join(map(chr, numbers))


ANSWERS = {
    "en": "Yes, I can respond in English.",

    "mr": unicode_text([
        2361,2379,44,32,2350,2368,32,
        2350,2352,2366,2336,2368,2340,32,
        2313,2340,2381,2340,2352,32,
        2342,2375,2314,32,2358,2325,2340,2379,46
    ]),

    "hi": unicode_text([
        2361,2366,2305,44,32,2350,2376,2306,32,
        2361,2367,2306,2342,2368,32,2350,2375,2306,32,
        2313,2340,2381,2340,2352,32,
        2342,2375,32,2360,2325,2340,2366,32,
        2361,2370,2305,2404
    ])
}


def language_command(question):

    raw = str(question or "").strip().strip("?!.")

    q = " ".join(
        re.findall("[a-z]+", raw.lower())
    )

    for name, code in [
        ("english", "en"),
        ("hindi", "hi"),
        ("marathi", "mr")
    ]:

        commands = {
            "you can speak " + name,
            "can you speak " + name,
            "can you speak in " + name,
            "do you speak " + name,
            "speak " + name,
            "speak in " + name,
            "please speak " + name,
            "please speak in " + name,
            "talk to me in " + name,
            "answer in " + name,
            "please answer in " + name,
            "reply in " + name,
            "respond in " + name,
            "switch to " + name,
            "use " + name,
            "from now on speak " + name
        }

        if q in commands:
            return code

    native_commands = {
        unicode_text([
            2350,2352,2366,2336,2368,2340,32,
            2348,2379,2354,2366
        ]): "mr",

        unicode_text([
            2350,2352,2366,2336,2368,2340,32,
            2313,2340,2381,2340,2352,32,
            2342,2381,2351,2366
        ]): "mr",

        unicode_text([
            2361,2367,2306,2342,2368,32,
            2350,2375,2306,32,2332,2357,2366,2348,32,
            2342,2379
        ]): "hi"
    }

    return native_commands.get(raw)


def get_field(request, name):

    if isinstance(request, dict):
        return request.get(name)

    return getattr(request, name, None)


def resume_context(previous):

    if isinstance(previous, dict):

        if previous.get("action") == "language_preference":
            return previous.get("prior_context")

    return previous


def language_reply(request, previous=None):

    language = language_command(
        get_field(request, "question")
    )

    if not language:
        return None

    previous = resume_context(previous)

    context = None

    if isinstance(previous, dict):

        context = {
            "mode": previous.get("mode"),
            "judgment_id": previous.get("judgment_id"),
            "answer": str(previous.get("answer", ""))[:3000],
            "results": previous.get("results", []),
            "sections": previous.get("sections", [])
        }

    return {
        "mode": "auto",
        "status": "ok",
        "action": "language_preference",
        "answer": ANSWERS[language],
        "preferred_language": language,
        "requested_language": language,
        "answer_language": language,
        "translation_status": "not_requested",
        "sources": [],
        "sections": [],
        "prior_context": context,
        "effective_question": (
            get_field(request, "previous_question")
            or "Switch reply language"
        )
    }
