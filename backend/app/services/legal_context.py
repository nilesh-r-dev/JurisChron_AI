"""Indian constitutional article routing and same-session reference resolution."""
import re,json,contextvars

URL="https://www.legislative.gov.in/static/uploads/2025/08/b9a933fb88c0a5afba254256bc55a3f0.pdf"
ARTICLE=re.compile(r"\barticles?\s*(?:contents\s*)?[:.#)\-–]*\s*(\d{1,4}[A-Za-z]{0,2})(?![\w])",re.I)
FOREIGN=re.compile(r"\b(?:united states|american|u\.?s\.? constitution|united kingdom|pakistan|bangladesh|nepal|germany|canada|australia|international|european|foreign constitution|un charter|articles of association|treaty|contract)\b",re.I)
OTHER_ACT=re.compile(r"\b(?:ipc|bns|bnss|crpc|cpc|bsa|penal code|nyaya sanhita|companies act|contract act|evidence act|act of|articles? of association)\b",re.I)
FOLLOW=re.compile(r"^(?:(?:please|plz|ok(?:ay|ey)?|so|and|i (?:can\s*not|cannot|can['’]?t|do not|don['’]?t) understand)\s*[,.:;!?-]*\s*)*(?:(?:above|previous|last) (?:question|answer|topic)|(?:this|that) (?:topic|one|question)|what(?: is (?:this|that|it)| does (?:this|that|it) mean)?|(?:explain|tell|describe|simplify)(?: (?:me|it|this|that|the above|above question|previous question|again|more|about it|about this|about that))*?(?: in (?:a )?(?:simple|easy|plain) (?:way|words|language|english))?|(?:meaning|simple meaning|more details)|(?:i (?:can\s*not|cannot|can['’]?t|do not|don['’]?t) understand)|(?:समजले नाही|समजलं नाही|सोप्या भाषेत सांगा|सोप्या भाषेत समजावून सांगा|सरल भाषा में समझाओ|आसान भाषा में समझाओ|समझ नहीं आया))\s*[?!.]*$",re.I)
OWNER_HISTORY=contextvars.ContextVar("jc_legal_turns",default=())

def is_follow(q):return isinstance(q,str) and len(q)<250 and bool(FOLLOW.fullmatch(" ".join(q.strip().split())))
def refs_for(q,old):
    old_refs=old(q)
    if not isinstance(q,str):return old_refs
    if FOREIGN.search(q):return [(a,n) for a,n in old_refs if a!="CONSTITUTION"]
    if OTHER_ACT.search(q):return old_refs
    matches=list(ARTICLE.finditer(q))
    if not matches:return old_refs
    # Indian-law workspace default only for a bare article or stated Constitution.
    # A specifically named different instrument must not be mapped onto India.
    if not re.search(r"\bconstitution\b|भारतीय संविधान|भारतीय राज्यघटना",q,re.I):
        tail=q[matches[-1].end():].strip(" ?.!,")
        if re.match(r"(?i)^(?:of|under|in)\b",tail) and not re.match(r"(?i)^in (?:simple|easy|plain)\b",tail):return old_refs
    inferred=[("CONSTITUTION",m.group(1).upper()) for m in matches]
    # Keep explicit other acts from the original parser, if present.
    return list(dict.fromkeys(old_refs+inferred))

def canonical(ref):
    act,num=ref
    return ("Constitution of India Article " if act=="CONSTITUTION" else act+" Section ")+num

def previous_reference(q,turns,refs):
    if not is_follow(q):return q
    # Walk backwards over only simple follow-ups. Never borrow a legal topic
    # from another conversation or across an intervening unrelated question.
    for t in reversed(list(turns)[-8:]):
        question=str(t.get("effective_question") or t.get("question") or "")
        found=refs(question)
        if len(found)==1:return canonical(found[0])+" — explain in simple language"
        if len(found)>1:return q
        if question and not is_follow(question):return q
        # A source's explicit act and section can recover older context.
        candidates=list(dict.fromkeys((s.get("act"),s.get("section")) for s in t.get("sources",[]) if isinstance(s,dict) and s.get("source_kind")=="public_statute" and s.get("primary",True) and isinstance(s.get("act"),str) and isinstance(s.get("section"),str)))
        if len(candidates)==1:return canonical(candidates[0])+" — explain in simple language"
        if len(candidates)>1:return q
    return q

def owner_turns(req,shared):
    history=OWNER_HISTORY.get()
    if history:return history
    sid=getattr(req,"session_id",None)
    if sid:
        hist=read_owner(sid,shared)
        if hist:return hist
    prior=getattr(req,"previous_question",None)
    if isinstance(prior,str) and prior.strip():return ({"question":prior[:4000]},)
    return ()

def read_owner(sid,shared):
    if not sid:return ()
    try:
        from backend.app.services.hybrid_feedback import db_path
        with shared.ro(db_path()) as c:
            if c is None:return ()
            row=c.execute("SELECT case_id FROM chat_sessions WHERE id=?",(str(sid),)).fetchone()
            if not row or row[0]:return ()
            rows=c.execute("SELECT question,response_json FROM chat_turns WHERE session_id=? ORDER BY id DESC LIMIT 8",(str(sid),)).fetchall()
            out=[]
            for question,raw in reversed(rows):
                try:data=json.loads(raw)
                except (ValueError,TypeError):data={}
                if not isinstance(data,dict):data={}
                out.append({"question":str(question)[:4000],"effective_question":data.get("effective_question"),"sources":data.get("sources") or [],"status":data.get("status"),"answer":str(data.get("answer") or "")[:2000]})
            return tuple(out)
    except Exception:return ()

def install_memory_context(app,shared):
    import inspect,asyncio
    routes=[r for r in app.routes if getattr(r,"path",None)=="/chat/memory" and "POST" in (getattr(r,"methods",None) or set()) and hasattr(r,"dependant")]
    if len(routes)!=1:return
    route=routes[0];original=route.dependant.call
    if getattr(original,"_jc_legal_history",False):return
    async def wrapper(*args,**kwargs):
        req=next((x for x in [*args,*kwargs.values()] if isinstance(getattr(x,"question",None),str)),None)
        history=await asyncio.to_thread(read_owner,getattr(req,"session_id",None),shared) if req is not None and not getattr(req,"case_id",None) else ()
        mark=OWNER_HISTORY.set(history)
        try:
            if inspect.iscoroutinefunction(original):return await original(*args,**kwargs)
            value=await asyncio.to_thread(original,*args,**kwargs)
            return await value if inspect.isawaitable(value) else value
        finally:OWNER_HISTORY.reset(mark)
    wrapper._jc_legal_history=True
    route.dependant.call=wrapper

MEANING=("Article 191 sets eligibility restrictions for a member of a state Legislative Assembly or Legislative Council (MLA or MLC). "
 "A person may be disqualified for a non-exempt government office of profit; a court's legal declaration of unsoundness of mind; undischarged insolvency; "
 "lack of Indian citizenship, voluntary foreign citizenship or the specified foreign allegiance; disqualification under parliamentary law; or disqualification under the Tenth Schedule. "
 "Being a Union or state minister alone does not amount to holding an office of profit for this article.")
def article_191(question):
    # This is a reviewed paraphrase, not a quotation from a contents page.
    answer=("**Article 191 — When someone cannot be an MLA or MLC**\n\n"
    "In simple words, Article 191 explains when a person cannot become or continue as a member of a state legislature. [S1]\n\n"
    "- They hold a government office of profit that is not legally exempted.\n"
    "- A competent court has legally declared them to be of unsound mind.\n"
    "- They are an undischarged insolvent (their insolvency has not been legally discharged).\n"
    "- They are not an Indian citizen, voluntarily acquired foreign citizenship, or meet the stated foreign allegiance conditions.\n"
    "- A law made by Parliament disqualifies them.\n"
    "- They are disqualified under the Tenth Schedule (anti-defection provisions).\n\n"
    "Being a Union or state minister alone is not an office-of-profit disqualification under this article. [S1]\n\n"
    "This is about eligibility for membership, not a criminal punishment. Whether it applies to a person depends on the facts and applicable law.\n\n"
    "**Official source:** Constitution of India, Article 191, Legislative Department edition dated 20 May 2026, PDF page 117 (printed page 86). Reviewed paraphrase, not verbatim text.")
    source={"label":"S1","document_id":"public-law:CONSTITUTION:191","filename":"Constitution of India — Article 191","page":117,"text":MEANING,"source_url":URL+"#page=117","source_kind":"public_statute","act":"CONSTITUTION","section":"191","primary":True,"source_kind_detail":"reviewed paraphrase"}
    return answer,[source]
