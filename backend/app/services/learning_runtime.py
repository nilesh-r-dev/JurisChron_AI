import asyncio
import os
import logging
from pathlib import Path
from backend.app.services.learning_studio import register_learning_studio, mask_language

_root = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "JurisChron_AI"
_studio = None

def enable(app):
    global _studio
    try:
        tokenfile = _root / "learning_owner_token.txt"
        if tokenfile.is_file():
            token = tokenfile.read_text(encoding="utf-8").strip()
            _studio = register_learning_studio(
                app, database=_root / "learning_studio.db", admin_token=token
            )
    except Exception:
        logging.getLogger(__name__).exception("Learning Studio disabled; existing chatbot unchanged")

def _eligible_general(request):
    try:
        from backend.app.services import general_chat as g
        q = str(getattr(request, "question", "") or "").strip()
        if not all(hasattr(g, name) for name in ("choose_general","LEGAL","LIVE","HIGH_STAKES")):
            return False
        if any(getattr(g,n).search(q) for n in ("LEGAL","LIVE","HIGH_STAKES")):
            return False
        return isinstance(g.choose_general(request), str)
    except Exception:
        return False

async def learned_reply(request):
    if _studio is None:
        return None
    if (getattr(request, "mode", "auto") or "auto") != "auto":
        return None
    if any(getattr(request,k,None) for k in (
        "case_id","compare_case_id","source_document_id",
        "source_document_id_a","source_document_id_b"
    )):
        return None
    q = str(getattr(request,"question","") or "").strip()
    if not q:
        return None
    explicit = q.lower().startswith("knowledge:")
    try:
        if explicit:
            prompt = q.split(":",1)[1].strip()
            if not prompt:
                return {"mode":"auto","status":"clarification_required",
                        "answer":"Enter a question after knowledge:.",
                        "action":"learned_knowledge","sections":[],"sources":[]}
            result = await asyncio.to_thread(
                _studio.lookup_published_general, prompt, route="general_knowledge"
            )
            if result:
                return result
            sources = await asyncio.to_thread(_studio.search, prompt, owner=False)
            answer = ("Published knowledge passages for reference; not independently verified.\n\n"
                      + "\n\n".join(f"- {s['text']} [{s['citation_id']}]" for s in sources)
                      if sources else "No matching published knowledge. Review and publish relevant learning material first.")
            return {"mode":"auto","action":"learned_knowledge",
                    "status":"retrieved" if sources else "not_found","answer":answer,
                    "sections":[],"sources":sources}
        if _eligible_general(request):
            return await asyncio.to_thread(
                _studio.lookup_published_general, q, route="general_knowledge"
            )
    except Exception:
        logging.getLogger(__name__).exception("Learning lookup failed; original chat remains available")
        if explicit:
            return {"mode":"auto","action":"learned_knowledge","status":"unavailable",
                    "answer":"Published knowledge could not be accessed. Check Learning Studio. No model fallback was used.",
                    "sections":[],"sources":[]}
    return None
