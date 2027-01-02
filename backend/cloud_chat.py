"""Cloud chat and an outbound, authenticated local Ollama worker.
Private tables remain inaccessible to client roles. No migration or grants needed.
"""
import hmac
import json
import logging
import os
import re
import time
from contextlib import contextmanager
from uuid import UUID, uuid4
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from psycopg.rows import dict_row
from psycopg.errors import QueryCanceled
from backend.cloud_auth import verified_identity, clean_response
from backend.cloud_retrieval import verified_session_id
from backend.cloud_schema import connect_database
from backend.cloud_workspace import rpc
from backend import cloud_shared as shared
from backend import cloud_qwen as qwen
from backend import cloud_case_summary as case_summary
from backend import cloud_knowledge as knowledge
from backend import cloud_quality as quality
from backend import cloud_case_preparation as preparation
from backend import cloud_case_law as case_law
from backend import cloud_agent as agent

router=APIRouter(prefix="/api/member")
worker_router=APIRouter(prefix="/api/ollama-worker")
LOG=logging.getLogger("uvicorn.error")
QUEUE_LOCK=536198242
# One worker per cloud pilot. A monotonic heartbeat is not a database credential.
_last_worker=0.0
MAX_AGE_SQL="created_at < now()-interval '5 minutes'"

class Input(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
class CreateSession(Input):
    case_id:UUID|None=None
class ChatInput(Input):
    question:str=Field(min_length=1,max_length=2000)
    use_ollama:StrictBool=False  # Legacy wire name: explicitly request a generated answer.
    allow_private_ai:StrictBool=False
    request_id:UUID|None=None
class SharedSearchInput(Input):
    question:str=Field(min_length=2,max_length=500)
    mode:str=Field(default="all",pattern="^(all|law|judgment)$")
class FeedbackInput(Input):
    rating:str=Field(pattern='^(up|down)$')
    reason:str=Field(default='',max_length=200)
    comment:str=Field(default='',max_length=2000)
class CompleteInput(Input):
    turn_id:UUID
    lease:UUID
    answer:str=Field(default='',max_length=10000)
    failed:StrictBool=False

@contextmanager
def db(identity=None):
    """Revalidate the active Auth session inside each privileged transaction."""
    try:
        with connect_database() as conn:
            with conn.cursor(row_factory=dict_row) as c:
                c.execute("SET LOCAL statement_timeout='8s'")
                c.execute("SET LOCAL lock_timeout='5s'")
                if identity:
                    token,uid,_=identity
                    sid=verified_session_id(token,uid)
                    c.execute("""SELECT 1 FROM auth.users u JOIN auth.sessions s ON s.user_id=u.id
                    JOIN jc_cloud.profiles p ON p.user_id=u.id WHERE u.id=%s AND s.id=%s
                    AND u.email_confirmed_at IS NOT NULL AND (s.not_after IS NULL OR s.not_after>now())""",(uid,sid))
                    if not c.fetchone():raise HTTPException(401,"Verified active session required")
                yield c
    except HTTPException:raise
    except Exception as exc:
        # Do not log queries, private case contents, tokens or exception text.
        LOG.warning("Chat transaction failed: %s (SQLSTATE %s)",type(exc).__name__,getattr(exc,'sqlstate',None) or '-')
        raise HTTPException(503,"Private chat service unavailable; retry shortly") from None

def lock(c):
    c.execute("SELECT pg_advisory_xact_lock(%s)",(QUEUE_LOCK,))

def worker_configured():
    return qwen.provider()=='ollama' and bool(re.fullmatch(r'[0-9a-f]{64}',os.getenv('JC_OLLAMA_WORKER_TOKEN','')))

def worker_online():
    return worker_configured() and _last_worker>0 and time.monotonic()-_last_worker<90

def ai_available():
    return qwen.configured() if qwen.provider()=='groq' else worker_online()

def worker_auth(request:Request):
    # No Supabase key or account token is shared with the worker.
    key=os.getenv('JC_OLLAMA_WORKER_TOKEN','')
    if not worker_configured():raise HTTPException(503,'Ollama worker not configured')
    supplied=request.headers.get('authorization','')
    if len(supplied)!=71 or not hmac.compare_digest(supplied,'Bearer '+key):
        raise HTTPException(401,'Worker authentication required')

def serialize(row):
    out=dict(row)
    for k,v in out.items():
        if isinstance(v,UUID):out[k]=str(v)
        elif hasattr(v,'isoformat'):out[k]=v.isoformat()
    s=out.get('status','')
    if s.startswith('running:'):out['status']='running'
    return out

def session(c,uid,sid,for_update=False):
    c.execute('SELECT id,case_id,title,updated_at FROM jc_cloud.sessions WHERE owner_id=%s AND id=%s'+(' FOR UPDATE' if for_update else ''),(uid,sid))
    row=c.fetchone()
    if not row:raise HTTPException(404,'Conversation not found')
    return row

def previous(c,uid,sid,limit=8):
    c.execute("""SELECT question,answer,status,seq,sources FROM jc_cloud.turns
    WHERE owner_id=%s AND session_id=%s AND status NOT LIKE 'running:%%' AND status<>'queued'
    ORDER BY seq DESC LIMIT %s""",(uid,sid,limit))
    return list(reversed(c.fetchall()))

def fallback(question,sources,mode,followup=None):
    if sources and all(x.get('source_kind') in ('public_law','public_judgment') for x in sources):
        return shared.chat_answer(question,sources,followup)
    if sources:
        return case_summary.summarize(question,sources)
    if re.fullmatch(r'(hi+|hello|hey|hii+|good morning|good evening)[!. ]*',question,re.I):
        return 'Hello! How can I help you today?'
    return ('No relevant indexed case passage was found. Try a specific keyword or index the document.' if mode=='retrieved'
            else 'AI generation is temporarily unavailable. Please try again or search your case documents.')

def retrieve(token,case_id,question,history,identity=None):
    if not case_id:return []
    focus=case_summary.focus(question,history)
    if case_summary.is_followup(question) and focus==question:
        focus='Summarize this case in simple language.'
    if identity is not None:
        # Privileged connection revalidates the user/session, still enforcing the
        # exact owner and case at every join. No external provider sees these rows.
        with db(identity) as c:
            rows=quality.owned_case_records(c,identity[1],case_id)
        broad=bool(case_summary.TIMELINE.search(question) or case_summary.TIMELINE.search(focus))
        return agent.private_sources(rows,focus,overview=broad)
    # Compatibility path for callers of the earlier authenticated RPC.
    dates=case_summary.question_dates(focus) or case_summary.question_dates(question)
    broad=not case_summary.excerpt_question(focus) and bool(case_summary.OVERVIEW.search(focus) or case_summary.TIMELINE.search(focus) or case_summary.TIMELINE.search(question))
    def lookup(q,overview):
        result=rpc('jc_search_case',token,{'p_case_id':str(case_id),'p_question':q[:500],'p_overview':overview})
        return result.get('sources',[]) if isinstance(result,dict) else []
    if dates:
        # Prioritize the requested date; include broad context for timelines.
        query=' '.join(d.strftime('%d %B %Y')+' '+d.isoformat() for d in dates)
        found=lookup(query,False)
        targeted=[x for x in found if set(case_summary.requested_dates(x.get('content','')))&set(dates)]
        if broad or not targeted:
            rest=lookup('',True)
            # Exact dates in the overview must also outrank merely similar words.
            found=targeted+[x for x in rest if set(case_summary.requested_dates(x.get('content','')))&set(dates)]+rest+found
        else:
            found=targeted+found
    else:
        query=' '.join(sorted(case_summary.terms(focus))) or focus
        found=lookup(query,broad)
        if not found and case_summary.is_followup(question):
            found=lookup('',True)
    unique=[];seen=set()
    for source in found:
        key=(source.get('document_id'),source.get('chunk_no'))
        if key not in seen:
            seen.add(key);unique.append(source)
    return unique[:8]


def expire(c,uid=None):
    # Expired jobs become honest fallbacks. No indefinite pending state.
    q="SELECT owner_id,id,question,sources FROM jc_cloud.turns WHERE (status='queued' OR status LIKE 'running:%%') AND "+MAX_AGE_SQL
    args=()
    if uid:q+=' AND owner_id=%s';args=(uid,)
    c.execute(q+' LIMIT 30 FOR UPDATE',args)
    for t in c.fetchall():
        c.execute("UPDATE jc_cloud.turns SET status=%s,answer=%s WHERE owner_id=%s AND id=%s",
                  ('retrieved' if t['sources'] else 'unavailable',fallback(t['question'],t['sources'],'offline'),t['owner_id'],t['id']))

@router.post('/shared/search')
def shared_search(payload:SharedSearchInput,identity=Depends(verified_identity)):
    search_state={}
    with db(identity) as c:
        if payload.mode!='judgment' and (len(shared.reference_topics(payload.question))>1 or len(chat_topics(payload.question))>1):
            sources=public_chat_sources(c,payload.question,payload.mode,diagnostics=search_state)
        else:
            sources=bounded_public_search(c,payload.question,payload.mode,search_state)
    if search_state.get('timed_out'):
        status,answer=search_timeout_answer(payload.question,sources)
        return clean_response({'status':status,'answer':answer,'sources':sources})
    return clean_response({'status':'retrieved' if sources else 'not_found',
                           'answer':shared.answer(payload.question,sources),'sources':sources})

@router.get('/chat/status')
def chat_status(identity=Depends(verified_identity)):
    with db(identity):pass
    return clean_response({'worker_configured':worker_configured(),'worker_online':ai_available(),
        'ai_provider':qwen.provider(),'ai_configured':ai_available(),
        'private_ai_allowed':qwen.private_enabled(),
        'model':qwen.MODEL if qwen.provider()=='groq' else 'Ollama'})

@router.get('/chat/sessions')
def sessions(identity=Depends(verified_identity)):
    uid=identity[1]
    with db(identity) as c:
        c.execute("SELECT id,case_id,title,updated_at FROM jc_cloud.sessions WHERE owner_id=%s ORDER BY updated_at DESC LIMIT 100",(uid,))
        rows=[serialize(r) for r in c.fetchall()]
    return clean_response({'sessions':rows})

@router.post('/chat/sessions')
def create_session(payload:CreateSession,identity=Depends(verified_identity)):
    uid=identity[1]
    with db(identity) as c:
        lock(c)
        if payload.case_id:
            c.execute('SELECT 1 FROM jc_cloud.cases WHERE owner_id=%s AND id=%s',(uid,payload.case_id))
            if not c.fetchone():raise HTTPException(404,'Case not found')
        c.execute('SELECT count(*) AS n FROM jc_cloud.sessions WHERE owner_id=%s',(uid,))
        if c.fetchone()['n']>=100:raise HTTPException(409,'Conversation limit reached')
        c.execute('INSERT INTO jc_cloud.sessions(owner_id,case_id,title) VALUES(%s,%s,%s) RETURNING id,case_id,title,updated_at',(uid,payload.case_id,'New conversation'))
        row=serialize(c.fetchone())
    return clean_response(row,201)

@router.get('/chat/sessions/{sid}')
def session_detail(sid:UUID,identity=Depends(verified_identity)):
    uid=identity[1]
    with db(identity) as c:
        s=serialize(session(c,uid,sid))
        expire(c,uid)
        c.execute("""SELECT t.id,t.seq,t.question,t.answer,t.status,t.sources,t.created_at,f.rating,f.reason,f.comment
           FROM jc_cloud.turns t LEFT JOIN jc_cloud.feedback f ON f.owner_id=t.owner_id AND f.turn_id=t.id
           WHERE t.owner_id=%s AND t.session_id=%s ORDER BY t.seq LIMIT 100""",(uid,sid))
        turns=[serialize(t) for t in c.fetchall()]
    return clean_response({'session':s,'turns':turns,'worker_online':ai_available()})


IMAGE_QUESTION=re.compile(r'\b(?:images?|photos?|pictures?|screenshots?|scans?|photographs?|ocr)\b|\.(?:jpe?g|png|webp)\b',re.I)

def image_sources(c,uid,case_id,question):
    # Runs only in db(identity) after session(c,uid,sid) has verified ownership.
    # The same owner and case are enforced on both the document and chunk join.
    ignored={'image','images','photo','photos','picture','pictures','screenshot','screenshots','scan','scans','ocr','read','written','extract','text','describe'}
    keywords=sorted(case_summary.terms(question)-ignored)[:20]
    q=' OR '.join(keywords)
    c.execute("""SELECT d.id::text AS document_id,d.filename,p.chunk_no,p.page_no,p.content,
               'private_case' AS source_kind,
               'OCR passage '||(p.chunk_no+1)::text AS source_reference
        FROM jc_cloud.documents d JOIN jc_cloud.document_chunks p
          ON p.owner_id=d.owner_id AND p.document_id=d.id
        WHERE d.owner_id=%s AND d.case_id=%s AND NOT d.deletion_pending AND d.media_type IN ('image/jpeg','image/png','image/webp')
          AND d.index_status IN ('ready','partial')
        ORDER BY (position(lower(d.filename) in lower(%s))>0) DESC,
          ts_rank_cd(p.search_vector,websearch_to_tsquery('pg_catalog.simple'::regconfig,%s)) DESC,
          p.chunk_no,d.filename,d.id LIMIT 8""",(uid,case_id,question[:2000],q))
    return c.fetchall()

def image_answer(sources,question='',focus=None):
    if not sources:
        return 'No readable image text has been indexed in this case. Open Documents and select Run OCR beside an image if needed. Photos without text cannot be visually interpreted by private source search.'
    parts=[]
    q=focus or question
    # When asked for analysis rather than a literal transcription, reuse the
    # private source-only date, timeline and case summarizer on OCR passages.
    if case_summary.requested_dates(q) or case_summary.TIMELINE.search(q) or case_summary.OVERVIEW.search(q):
        parts.append(case_summary.summarize(question,sources,q))
    else:
        # Surface matching lines from document forms even when the OCR text
        # lacks sentence punctuation. A quote, not an inferred field value.
        ignored={'image','images','photo','photos','picture','pictures','screenshot','screenshots','scan','scans','ocr','read','written','extract','text','describe'}
        keys=case_summary.terms(q)-ignored
        matches=[]
        for i,source in enumerate(sources,1):
            for line in source['content'].splitlines():
                overlap=keys & case_summary.terms(line)
                if overlap:matches.append((-len(overlap),i,line))
        if matches:
            parts.append('### Relevant details\n\n'+'\n'.join('- '+case_summary.format_piece(line,i,380) for _,i,line in sorted(matches)[:5]))
    # A focused question should not be followed by a complete dump of all
    # OCR text. Explicit transcription remains available.
    if not parts or re.search(r'\b(?:transcribe|extract (?:all |the )?text|(?:all|full|entire) (?:text|transcription)|what is written|read (?:the |this )?(?:image|photo))\b',question,re.I):
        parts.append('### Text found in the uploaded images')
        for i,source in enumerate(sources[:4],1):
            parts.append(case_summary.safe_md(case_summary.trim(source['content'],1200))+' [S'+str(i)+']')
    parts.append('These are OCR-derived excerpts, not a visual interpretation. Check important names, dates and amounts with the original images.')
    return '\n\n'.join(parts)

def use_case_context(question, case_id):
    if not case_id:
        return False
    if case_law.requested(question) or preparation.requested(question) or IMAGE_QUESTION.search(question) or case_summary.excerpt_question(question) or case_summary.who_question(question):
        return True
    if case_summary.OVERVIEW.search(question) or case_summary.TIMELINE.search(question) or case_summary.question_dates(question):
        return True

    if re.search(
        r"\b(?:my case|this case|uploaded|my documents?|"
        r"this document|case documents?|dossier|"
        r"petitioner|respondent|case summary|case timeline)\b",
        question, re.I
    ):
        return True

    if re.search(
        r"\b(?:traffic rules?|road safety|driving rules?|"
        r"constitution|article\s+\d+|section\s+\d+|"
        r"motor vehicles act|case law|precedents?)\b",
        question, re.I
    ):
        return False

    if re.match(
        r"\s*(?:what (?:is|are)|define|explain|"
        r"generate|write|create|how to|difference between)\s+",
        question, re.I
    ):
        if not re.search(
            r"\b(?:evidence|invoice|payment|hearing|"
            r"judgment|parties|contract|document|"
            r"allegations?|claim|dispute)\b",
            question, re.I
        ):
            return False

    return True


GENERAL_INFORMATION_HEADING=qwen.GENERAL_INFORMATION_HEADING

def chat_topics(question):
    """Bound retrieval of independently asked topics. Ordinary prompts stay intact."""
    return agent.split_topics(question)

PRIVATE_KNOWLEDGE_REQUEST=re.compile(
    r"\b(?:learning studio|my (?:saved )?(?:knowledge|notes|lessons|files|documents|pdfs?)|"
    r"my uploaded (?:files|documents|pdfs?)|(?:from|according to|in) (?:my|the) (?:saved |uploaded )?(?:notes|lessons|knowledge|documents|files|pdfs?)|"
    r"(?:from|according to|in) (?:your )?(?:saved|uploaded) (?:notes|lessons|knowledge|documents|files|pdfs?))\b",re.I)

def bounded_public_search(c,question,mode='all',diagnostics=None):
    """Isolate slow public retrieval inside a savepoint, preserving the chat transaction."""
    def run():
        return shared.search(c,question) if mode=='all' else shared.search(c,question,mode)
    # Unit-test cursors and offline exporters need no PostgreSQL savepoint.
    if getattr(c,'connection',None) is None:
        return run()
    try:
        with c.connection.transaction():
            c.execute("SET LOCAL statement_timeout='4500ms'")
            found=run()
            c.execute("SET LOCAL statement_timeout='8s'")
        return found
    except QueryCanceled:
        if diagnostics is not None:diagnostics['timed_out']=True
        LOG.warning('Public legal retrieval exceeded statement timeout')
        return []

def search_timeout_answer(question,sources):
    if sources:
        return 'retrieved',shared.answer(question,sources)+'\n\nSome source searches took too long; the results may be incomplete.'
    return 'unavailable','Legal source search took too long. Please retry with a more specific Act, article, section or judgment title.'

def public_chat_sources(c,question,mode='all',*,diagnostics=None):
    """Try each clearly separated legal topic; keep citation evidence in fair order."""
    topics=[]
    for part in chat_topics(question):
        if not shared.is_legal(part):continue
        # Compare explicitly named sections/articles of one identifiable Act.
        # A bare 'section 99' or ambiguous cross-Act request stays unguessed.
        if shared.exact_ref(part) is False:
            refs=shared.reference_topics(part)
            if refs:
                topics.extend(shared.canonical_question(act,n) for act,n in refs[:4])
            # Never attach evidence from a guessed Act.
            continue
        topics.append(part)
    groups=[]
    cache={}
    started=time.monotonic()
    for part in topics[:4]:
        if time.monotonic()-started>=9:
            if diagnostics is not None:diagnostics['timed_out']=True
            break
        key=(mode,re.sub(r'\s+',' ',part.casefold()).strip())
        if key not in cache:cache[key]=bounded_public_search(c,part,mode,diagnostics)
        groups.append(cache[key])
    out=[];seen=set()
    for rank in range(8):
        for group in groups:
            if rank>=len(group):continue
            source=group[rank]
            key=(source.get('source_id'),source.get('chunk_no'),source.get('source_reference'))
            if key not in seen:
                seen.add(key);out.append(source)
                if len(out)==8:return out
    return out

MIXED_PRIVATE_CONTEXT=re.compile(r'\b(?:my case|this case|our case|uploaded (?:case|document|pdf|file)|my (?:court |case )?documents?)\b',re.I)

def mixed_tasks(question,case_id):
    """Treat a pasted checklist as separate tasks, not one dominant intent."""
    items=agent.explicit_topics(question)
    if not items or not (case_id or any(
            preparation.requested(q) or case_law.requested(q) or case_summary.OVERVIEW.search(q)
            or PRIVATE_KNOWLEDGE_REQUEST.search(q) or MIXED_PRIVATE_CONTEXT.search(q) for q in items)):
        return []
    return items

def mixed_plan(c,uid,case_id,items):
    tasks=[]
    for q in items[:agent.MAX_TOPICS]:
        if preparation.requested(q):kind='preparation'
        elif case_law.requested(q):kind='case_law'
        elif PRIVATE_KNOWLEDGE_REQUEST.search(q):kind='private_learning'
        elif MIXED_PRIVATE_CONTEXT.search(q):kind='case'
        elif not use_case_context(q,case_id) and shared.is_legal(q):kind='public'
        elif case_id or case_summary.OVERVIEW.search(q):kind='case'
        else:kind='general'
        tasks.append((q,kind))
    needs_case=case_id and any(kind in ('preparation','case_law','case') for _,kind in tasks)
    rows=quality.owned_case_records(c,uid,case_id) if needs_case else []
    inventory=quality.coverage(c,uid,case_id) if needs_case and any(k=='preparation' for _,k in tasks) else []
    results=[]
    started=time.monotonic()
    for q,kind in tasks:
        sources=[];answer=None
        if kind=='public':
            state={}
            if time.monotonic()-started>=12:state['timed_out']=True
            else:sources=public_chat_sources(c,q,diagnostics=state)
            if state.get('timed_out'):_,answer=search_timeout_answer(q,sources)
            else:answer=shared.chat_answer(q,sources)
            if re.search(r'\b(?:in|into)\s+(?:marathi|hindi)\b',q,re.I) and not shared.localized_traffic(q,sources):
                answer+='\n\nA translated source-based explanation is not available for this question. For translation, ask this public-law question separately in General conversation.'
        results.append((q,kind,answer,sources))
    return results,rows,inventory

def mixed_answer(items,plan,rows,inventory,history,case_id):
    """Separate each answer and remap citations into one shared source list.
    Never send the composite message or any selected-case content to a model.
    """
    parts=[];sources=[];seen={}
    stitched=quality.stitch_overlapping_rows(list(quality.unique_rows(rows)))
    for n,(q,kind,answer,local) in enumerate(plan,1):
        if answer is None:
            if kind=='private_learning':
                answer='Ask this saved-knowledge question separately in General conversation so I can search the correct private library.'
            elif kind in ('case','case_law','preparation') and not case_id:
                answer='Select the relevant case in Case context to answer this from your uploaded records.'
            elif kind=='preparation':
                answer,local=preparation.analyze(q,stitched,inventory,history)
            elif kind=='case_law':
                answer,local=case_law.answer(stitched)
            elif kind=='case':
                local=agent.private_sources(rows,q,overview=bool(case_summary.OVERVIEW.search(q) or case_summary.TIMELINE.search(q)))
                answer=agent.private_answer(q,local,q)
            else:
                answer='Ask this general question separately in General conversation for a generated explanation.'
        indexes={}
        for i,row in enumerate(local,1):
            key=(row.get('source_kind'),agent.key(row,private=row.get('source_kind')=='private_case'),row.get('content'))
            if key not in seen:
                sources.append(row);seen[key]=len(sources)
            indexes[i]=seen[key]
        answer=re.sub(r'(?<!\\)\[S(\d+)\]',lambda m:'[S'+str(indexes[int(m.group(1))])+']' if int(m.group(1)) in indexes else '[source not available]',answer)
        parts.append('## '+str(n)+'. '+case_summary.safe_md(q)+'\n\n'+answer)
    if len(items)>len(plan):parts.append('Additional questions were not processed in this turn. Please submit the remaining items separately.')
    return '\n\n'.join(parts),sources

def hosted_checked_answer(answer,sources,question,legal_general,followup=None):
    """Allow unsourced general education, never pretend an unmatched passage is a citation."""
    answer=shared.clean_generated(answer).replace('General information (not verified against the library)',GENERAL_INFORMATION_HEADING)
    if shared.reference_note(question,sources) and not re.search(r'\[S\d+\]',answer):
        return 'retrieved',fallback(question,sources,'failed',followup),sources
    if sources and answer.strip() and len(answer)<=10000 and not re.search(r'\[S\d+\]',answer):
        # Only accept a wholly ungrounded answer when the model explicitly
        # labels it. Drop unrelated retrieved excerpts from the displayed turn.
        if GENERAL_INFORMATION_HEADING.casefold() in answer.casefold():
            return 'draft',answer.strip(),[]
    status,text=checked_answer(answer,sources,question,False,followup)
    if status=='draft' and legal_general and not sources and GENERAL_INFORMATION_HEADING.casefold() not in text.casefold():
        text='**'+GENERAL_INFORMATION_HEADING+'**\n\n'+text
    if status=='draft' and sources and legal_general:
        omitted=shared.omission_notice(question,sources)
        if omitted and not re.search(r'\b(?:omitted|repealed|struck down|no longer (?:valid|operative|in force))\b',text,re.I):
            return 'retrieved',omitted,sources
        note=shared.repeal_notice(question,sources)
        if note and not re.search(r'\b(?:repeal(?:ed|s)?|savings|replaced)\b',text,re.I):
            text+='\n\n**Legal status:** '+note
    return status,shared.with_reference_note(question,sources,text) if legal_general else text,sources

def existing_request(c,uid,sid,payload):
    if payload.request_id is None:return None
    c.execute("SELECT id,session_id,seq,question,answer,status,sources,created_at FROM jc_cloud.turns WHERE owner_id=%s AND id=%s",(uid,payload.request_id))
    row=c.fetchone()
    if row:
        if str(row['session_id'])!=str(sid) or row['question']!=payload.question:
            raise HTTPException(409,'Request identifier already used')
        return serialize({k:v for k,v in row.items() if k!='session_id'})
    return None

@router.post('/chat/sessions/{sid}/turns')
def ask(sid:UUID,payload:ChatInput,background_tasks:BackgroundTasks,identity=Depends(verified_identity)):
    token,uid,_=identity
    search_state={}
    with db(identity) as c:
        s=session(c,uid,sid)
        existing=existing_request(c,uid,sid,payload)
        if existing:return clean_response(existing,200)
        history=previous(c,uid,sid)
        multi=mixed_tasks(payload.question,s['case_id'])
        # A vague follow-up to a mixed turn must not reuse that full prompt
        # as model context or silently select the last intent.
        previous_focus=case_summary.focus(payload.question,history)
        if not multi and case_summary.is_followup(payload.question) and mixed_tasks(previous_focus,s['case_id']):
            multi=[payload.question]
            plan=[(payload.question,'clarify','Which numbered question would you like me to explain further? Please repeat that question or name its topic.',[])]
            mixed_rows=[];mixed_inventory=[]
        elif multi:
            plan,mixed_rows,mixed_inventory=mixed_plan(c,uid,s['case_id'],multi)
        else:
            focus=case_summary.focus(payload.question,history)
            preparation_request=preparation.continued(payload.question,history) or bool(s['case_id'] and (preparation.ROLE_ONLY.fullmatch(payload.question) or preparation.party.stated_reference(payload.question)))
            preparation_context=bool(s['case_id'] and preparation_request)
            law_request=not preparation_request and (case_law.requested(payload.question) or
                (case_summary.is_followup(payload.question) and case_law.requested(focus)))
            law_context=bool(s['case_id'] and law_request)
            case_context=preparation_context or law_context or use_case_context(focus,s['case_id'])
            law_rows=quality.owned_case_records(c,uid,s['case_id']) if law_context else []
            preparation_rows=preparation_inventory=None
            if preparation_context:
                preparation_rows=quality.owned_case_records(c,uid,s['case_id'])
                preparation_inventory=quality.coverage(c,uid,s['case_id'])
            image_context=bool(not law_context and not preparation_context and s['case_id'] and IMAGE_QUESTION.search(focus+' '+payload.question))
            if image_context:case_context=True
            private_image_sources=image_sources(c,uid,s['case_id'],focus) if image_context else None
            if s['case_id'] and case_summary.is_followup(payload.question) and not history:
                case_context=True
            # Public legal follow-ups use only re-retrieved approved sources. For
            # general dialogue, use a previous prompt only if it was successfully
            # generated in the same non-case conversation.
            query=shared.question_context(payload.question,history)
            if not s['case_id'] and case_summary.is_followup(payload.question) and focus!=payload.question:
                prior=next((h for h in reversed(history) if h.get('question')==focus),None)
                if prior and (prior.get('status')=='draft' or shared.is_legal(focus)):
                    query=focus+'\nFollow-up: '+payload.question
            retrieval_query=focus if case_summary.is_followup(payload.question) and focus!=payload.question else payload.question
            legal_general=not law_request and not preparation_request and not case_context and shared.is_legal(retrieval_query)
            # Only the active topic determines follow-up privacy. A previous
            # private turn with no matches is still private.
            active_history=[]
            if case_summary.is_followup(payload.question):
                for h in reversed(history):
                    active_history.append(h)
                    if not case_summary.is_followup(h.get('question','')):break
            private_followup=bool(not s['case_id'] and any(
                PRIVATE_KNOWLEDGE_REQUEST.search(h.get('question','')) or
                any(x.get('source_kind')=='private_learning' for x in (h.get('sources') or []))
                for h in active_history))
            private_request=bool(not s['case_id'] and (private_followup or PRIVATE_KNOWLEDGE_REQUEST.search(focus) or PRIVATE_KNOWLEDGE_REQUEST.search(payload.question)))
            ambiguous=bool(not preparation_request and not s['case_id'] and not private_request and len(chat_topics(retrieval_query))==1
                           and shared.exact_ref(retrieval_query) is False and not shared.reference_topics(retrieval_query))
            public_sources=public_chat_sources(c,retrieval_query,diagnostics=search_state) if legal_general and not private_request else []
            learned=saved=None
            if not search_state.get('timed_out') and not law_request and not preparation_request and not s['case_id'] and not ambiguous:
                # General legal questions should be explained from approved public
                # sources (or general model knowledge), never silently replaced
                # with a private PDF excerpt. Deliberately taught exact lessons
                # remain available; explicit private requests stay private.
                if not public_sources or private_request:
                    learning_query=PRIVATE_KNOWLEDGE_REQUEST.sub(' ',focus).strip() if private_request else focus
                    learned=knowledge.lookup(c,uid,learning_query or focus,allow_documents=private_request or not legal_general)
                if not learned and not private_request and payload.use_ollama and len(chat_topics(retrieval_query))==1:
                    saved=knowledge.reusable(c,uid,payload.question,public_sources,legal_general)
    if multi:
        multi_answer,sources=mixed_answer(multi,plan,mixed_rows,mixed_inventory,history,s['case_id'])
    elif preparation_context:
        # Review all bounded private indexed rows and the complete file
        # inventory, then persist only the cited sources. No model receives them.
        prep_rows=quality.stitch_overlapping_rows(list(quality.unique_rows(preparation_rows)))
        preparation_answer,sources=preparation.analyze(payload.question,prep_rows,preparation_inventory,history)
    elif preparation_request:
        preparation_answer='Select your case in Case context (or create a case and upload your documents). I can review your case evidence, disputes, weaknesses and missing documents privately. Tell me which party you represent.'
        sources=[]
    elif law_context:
        law_answer,sources=case_law.answer(quality.stitch_overlapping_rows(list(quality.unique_rows(law_rows))))
    elif law_request:
        law_answer='Which case, document or situation do you mean? Select the document in Case context, or describe the legal issue in this general conversation.'
        sources=[]
    else:
        sources=private_image_sources if image_context else (retrieve(token,s['case_id'],payload.question,history,identity=identity) if case_context else (learned['sources'] if learned else public_sources))
    # Owner explicitly chose private source-only processing. Selected case
    # questions and past case conversations never go to hosted inference.
    allow_private=False
    want_hosted=(not multi and not search_state.get('timed_out') and not law_request and not preparation_request and not learned and not saved and not private_request and not ambiguous and payload.use_ollama and qwen.configured() and
        qwen.eligible(s['case_id'],case_context,legal_general,sources,allow_private))
    want_model=(not multi and not search_state.get('timed_out') and not law_request and not preparation_request and not learned and not saved and not private_request and not ambiguous and payload.use_ollama and worker_online() and not s['case_id'] and not case_context
        and (not legal_general or bool(sources)))
    hosted_lease=None
    with db(identity) as c:
        lock(c); s=session(c,uid,sid,True); expire(c,uid)
        existing=existing_request(c,uid,sid,payload)
        if existing:return clean_response(existing,200)
        c.execute("SELECT count(*) AS n,coalesce(max(seq),0) AS latest FROM jc_cloud.turns WHERE owner_id=%s AND session_id=%s",(uid,sid))
        count=c.fetchone()
        if count['n']>=100:raise HTTPException(409,'Conversation turn limit reached')
        c.execute("SELECT 1 FROM jc_cloud.turns WHERE owner_id=%s AND (status='queued' OR status LIKE 'running:%%') LIMIT 1",(uid,))
        if c.fetchone():raise HTTPException(409,'A response is already being generated')
        c.execute("SELECT count(*) AS n FROM jc_cloud.turns WHERE owner_id=%s AND created_at>now()-interval '24 hours'",(uid,))
        if c.fetchone()['n']>=60:raise HTTPException(429,'Daily chat limit reached')
        if want_model or want_hosted:
            c.execute("SELECT count(*) AS n FROM jc_cloud.turns WHERE (status='queued' OR status LIKE 'running:%') AND NOT ("+MAX_AGE_SQL+")")
            if c.fetchone()['n']>=10:want_model=want_hosted=False
        # A context race prevents a later turn being grounded in the wrong history.
        if count['latest']!=(history[-1]['seq'] if history else 0):
            raise HTTPException(409,'Conversation changed; refresh and try again')
        mode='offline' if payload.use_ollama and not ai_available() else 'retrieved'
        if multi:
            status,answer=('retrieved' if sources else 'not_found'),multi_answer
        elif preparation_request:
            status,answer=('retrieved' if sources else 'not_found'),preparation_answer
        elif law_request:
            status,answer=('retrieved' if sources else 'not_found'),law_answer
        elif ambiguous:
            status,answer='not_found','Which Act do you mean? Please include the Act name and section number, for example IPC Section 202 or BNS Section 202.'
        elif search_state.get('timed_out'):
            status,answer=search_timeout_answer(retrieval_query,sources)
        elif learned:
            status,answer='retrieved',learned['answer']
        elif saved:
            status,answer='draft',saved
        elif private_request and not sources:
            status,answer='not_found','No matching saved knowledge passage was found. Try a more specific question.'
        elif want_hosted:
            hosted_lease='running:'+str(uuid4())
            status,answer=hosted_lease,''
        elif want_model: status,answer='queued',''
        else:
            status='retrieved' if sources else ('ok' if re.fullmatch(r'(hi+|hello|hey|hii+|good morning|good evening)[!. ]*',payload.question,re.I) else 'unavailable')
            answer=fallback(retrieval_query if legal_general else payload.question,sources,mode,
                            payload.question if legal_general and retrieval_query!=payload.question else None)
            if case_context:
                status='retrieved' if sources else ('ok' if case_summary.excerpt_question(focus) else 'not_found')
                answer=image_answer(sources,payload.question,focus) if image_context else agent.private_answer(payload.question,sources,focus)
            if not sources and legal_general:
                status,answer='not_found',shared.answer(retrieval_query,[])
            elif not sources and not case_context and status!='ok':
                if payload.use_ollama and qwen.provider()=='groq' and s['case_id'] and not allow_private:
                    answer='No matching source was found. Start a general conversation to ask this question, or use case document search.'
                else:
                    answer='AI generation is temporarily unavailable. Please try again shortly.' if payload.use_ollama else 'No relevant source was found. Use Ask AI for a generated response or open Legal Research for public sources.'
        c.execute("""INSERT INTO jc_cloud.turns(owner_id,session_id,seq,question,answer,status,sources,id)
        VALUES(%s,%s,%s,%s,%s,%s,%s::jsonb,%s) RETURNING id,seq,question,answer,status,sources,created_at""",
        (uid,sid,count['latest']+1,payload.question,answer,status,json.dumps(sources),payload.request_id or uuid4()))
        turn=serialize(c.fetchone())
        c.execute("UPDATE jc_cloud.sessions SET updated_at=now(),title=CASE WHEN title='New conversation' THEN %s ELSE title END WHERE owner_id=%s AND id=%s",
                  (payload.question[:120],uid,sid))
    # Reserve first, then return the saved turn before the hosted model runs.
    # Older clients without a request ID keep the original synchronous response.
    if hosted_lease:
        model_question=query if not s['case_id'] and case_summary.is_followup(payload.question) else payload.question
        args=(identity,uid,sid,turn,hosted_lease,model_question,sources,retrieval_query,legal_general)
        if payload.request_id:
            background_tasks.add_task(complete_hosted_background,*args)
        else:
            turn=complete_hosted(*args)
    return clean_response(turn,201)

def complete_hosted(identity,uid,sid,turn,hosted_lease,model_question,sources,retrieval_query,legal_general):
    final_sources=sources
    followup=model_question.split("\nFollow-up: ",1)[1] if legal_general and "\nFollow-up: " in model_question else None
    if legal_general:model_question=shared.normalize_reference_query(model_question)
    started=time.monotonic()
    planner_error=None
    if legal_general:
        # This path is scheduled only for a general chat with public sources.
        # Revalidate the session for any additional database tools; never let
        # the model supply SQL, arbitrary queries, URLs or private context.
        def search_public(query,mode):
            with db(identity) as c:
                active=session(c,uid,sid)
                if active['case_id']:return []
                return bounded_public_search(c,query,mode)
        try:
            sources=agent.refine_public(retrieval_query,sources,qwen.choose_research_actions,search_public)
            final_sources=sources
        except qwen.HostedError as exc:
            # A provider-wide rejection cannot be solved by immediately
            # spending another request on the same provider.
            if exc.kind in ('rate_limited','invalid_key','invalid_key_format','access_denied','model_unavailable','not_configured'):
                planner_error=exc
            LOG.warning('Optional research planner unavailable: %s',exc.kind)
        except Exception as exc:
            LOG.warning('Optional research step unavailable: %s',type(exc).__name__)
    try:
        if planner_error:raise planner_error
        text=qwen.generate(model_question,sources,[],False,False)
        status,answer,final_sources=hosted_checked_answer(text,sources,retrieval_query,legal_general,followup)
        # A successful, fast model response with invalid citations can trigger
        # one corrective generation. Do not add latency to good answers, and
        # never keep a failed repair or repeat a provider failure.
        primary_gap=legal_general and status=='draft' and bool(final_sources) and agent.primary_citation_missing(retrieval_query,answer,final_sources)
        needs_repair=legal_general and bool(sources) and all(agent.approved(x) for x in sources) and (primary_gap or (status=='retrieved' and not shared.omission_notice(retrieval_query,sources) and not shared.plain_provision(retrieval_query,sources,followup)))
        if needs_repair:
            if primary_gap:
                status,answer,final_sources='retrieved',fallback(retrieval_query,sources,'failed',followup),sources
            if time.monotonic()-started<22:
                try:
                    revised=qwen.repair_grounded_answer(model_question,sources)
                    checked,body,evidence=hosted_checked_answer(revised,sources,retrieval_query,legal_general,followup)
                    if checked=='draft' and evidence and not agent.primary_citation_missing(retrieval_query,body,evidence):
                        status,answer,final_sources=checked,body,evidence
                except Exception as exc:
                    LOG.warning('Optional grounding repair unavailable: %s',type(exc).__name__)
    except qwen.HostedError as exc:
        LOG.warning('Hosted answer fallback: %s',exc.kind)
        status,answer=checked_answer('',sources,retrieval_query,True,followup)
        if not sources:
            if exc.kind=='rate_limited':
                answer='AI usage limit reached. Please try again later.'
            elif exc.kind in ('invalid_key','invalid_key_format','access_denied','model_unavailable','request_rejected'):
                answer='AI service configuration needs attention. Please try again after it is restored.'
            elif exc.kind in ('connection_timeout','connection_failed','tls_failed','provider_unavailable'):
                answer='AI service could not connect. Please try again shortly.'
    except Exception as exc:
        LOG.warning('Hosted answer generation failed: %s',type(exc).__name__)
        status,answer=checked_answer('',sources,retrieval_query,True,followup)
    with db(identity) as c:
        c.execute("UPDATE jc_cloud.turns SET status=%s,answer=%s,sources=%s::jsonb "
            "WHERE owner_id=%s AND session_id=%s AND id=%s AND status=%s "
            "AND NOT ("+MAX_AGE_SQL+") "
            "RETURNING id,seq,question,answer,status,sources,created_at",
            (status,answer,json.dumps(final_sources),uid,sid,turn['id'],hosted_lease))
        row=c.fetchone()
        if not row:raise HTTPException(409,'Conversation changed; refresh and try again')
        turn=serialize(row)
    return turn

def complete_hosted_background(*args):
    try:
        complete_hosted(*args)
    except Exception as exc:
        # A deleted conversation or interrupted database transaction should not
        # crash the response task. Pending turns expire to an honest fallback.
        LOG.warning('Hosted answer finalization interrupted: %s',type(exc).__name__)

@router.post('/chat/turns/{tid}/feedback')
def feedback(tid:UUID,payload:FeedbackInput,identity=Depends(verified_identity)):
    uid=identity[1]
    with db(identity) as c:
        c.execute("SELECT 1 FROM jc_cloud.turns WHERE owner_id=%s AND id=%s AND status<>'queued' AND status NOT LIKE 'running:%%'",(uid,tid))
        if not c.fetchone():raise HTTPException(404,'Answer not found')
        c.execute("""INSERT INTO jc_cloud.feedback(owner_id,turn_id,rating,reason,comment) VALUES(%s,%s,%s,%s,%s)
        ON CONFLICT(owner_id,turn_id) DO UPDATE SET rating=excluded.rating,reason=excluded.reason,comment=excluded.comment,updated_at=now()""",
        (uid,tid,payload.rating,payload.reason,payload.comment))
    return clean_response({'saved':True})

@router.delete('/chat/sessions/{sid}')
def remove(sid:UUID,identity=Depends(verified_identity)):
    uid=identity[1]
    with db(identity) as c:
        session(c,uid,sid,True)
        c.execute('DELETE FROM jc_cloud.sessions WHERE owner_id=%s AND id=%s',(uid,sid))
    return clean_response({'deleted':True})

@worker_router.post('/claim',dependencies=[Depends(worker_auth)])
def claim():
    global _last_worker
    with db() as c:
        lock(c);expire(c)
        # Only explicitly queued jobs. Neither user email nor owner/case IDs leave this endpoint.
        c.execute("""SELECT t.owner_id,t.id,t.session_id,t.seq,t.question,t.sources,s.case_id
        FROM jc_cloud.turns t JOIN jc_cloud.sessions s ON s.owner_id=t.owner_id AND s.id=t.session_id
        WHERE t.status='queued' AND s.case_id IS NULL
        AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(t.sources) AS x
          WHERE coalesce(x->>'source_kind','private_case') NOT IN ('public_law','public_judgment'))
        AND t.created_at>now()-interval '5 minutes' AND NOT EXISTS
        (SELECT 1 FROM jc_cloud.turns WHERE status LIKE 'running:%' AND created_at>now()-interval '5 minutes')
        ORDER BY t.created_at,t.id LIMIT 1 FOR UPDATE OF t SKIP LOCKED""")
        job=c.fetchone()
        if not job:
            _last_worker=time.monotonic()
            return clean_response({'job':None})
        if PRIVATE_KNOWLEDGE_REQUEST.search(job['question']):
            c.execute("UPDATE jc_cloud.turns SET status='not_found',answer=%s WHERE owner_id=%s AND id=%s",
                      ('Private knowledge is searched only inside your workspace.',job['owner_id'],job['id']))
            _last_worker=time.monotonic()
            return clean_response({'job':None})
        lease=str(uuid4())
        c.execute("UPDATE jc_cloud.turns SET status=%s WHERE owner_id=%s AND id=%s",('running:'+lease,job['owner_id'],job['id']))
        c.execute("""SELECT question,status,sources FROM jc_cloud.turns WHERE owner_id=%s AND session_id=%s AND seq<%s
          AND status NOT LIKE 'running:%%' AND status<>'queued' ORDER BY seq DESC LIMIT 4""",(job['owner_id'],job['session_id'],job['seq']))
        # Never send a private saved lesson, private-source turn or its
        # dependent follow-up to the legacy operator laptop. Only a standalone
        # previously generated general question is eligible.
        history=[]
        for x in reversed(c.fetchall()):
            if (x['status']=='draft' and not PRIVATE_KNOWLEDGE_REQUEST.search(x['question'])
                and not case_summary.is_followup(x['question'])
                and all(src.get('source_kind') in ('public_law','public_judgment') for src in x['sources'])):
                history.append({'question':x['question'][:600],'answer':''})
    _last_worker=time.monotonic()
    return clean_response({'job':{'turn_id':str(job['id']),'lease':lease,'question':job['question'],'case_context':bool(job['case_id'] and any(x.get('source_kind','private_case')=='private_case' for x in job['sources'])),
      'sources':[{'ref':f'S{i+1}','content':x['content'],'source_kind':x.get('source_kind','private_case'),'title':x.get('filename',''),'locator':x.get('source_reference','')} for i,x in enumerate(job['sources'])],'history':history if not job['case_id'] or any(x.get('source_kind','private_case')=='private_case' for x in job['sources']) else []}})

def checked_answer(answer,sources,question,failed,followup=None):
    answer=shared.clean_generated(answer)
    if failed or not answer.strip() or len(answer)>10000:
        return ('retrieved' if sources else 'unavailable',fallback(question,sources,'failed',followup))
    if sources:
        refs=re.findall(r'\[S(\d+)\]',answer)
        if not refs or any(len(n)>3 or not 1<=int(n)<=len(sources) for n in refs) or not shared.acceptable_explanation(answer,sources,question):
            return 'retrieved',fallback(question,sources,'failed',followup)
        return 'draft',answer.strip()
    # Never display synthetic legal sources in general conversation.
    if re.search(r'\[S\d+\]',answer):return 'unavailable',fallback(question,[],'failed')
    return 'draft',answer.strip()

@worker_router.post('/complete',dependencies=[Depends(worker_auth)])
def complete(payload:CompleteInput):
    global _last_worker
    with db() as c:
        c.execute("SELECT owner_id,id,question,sources FROM jc_cloud.turns WHERE id=%s AND status=%s AND NOT ("+MAX_AGE_SQL+") FOR UPDATE",(payload.turn_id,'running:'+str(payload.lease)))
        job=c.fetchone()
        if not job:raise HTTPException(404,'Job expired or lease invalid')
        status,answer=checked_answer(payload.answer,job['sources'],job['question'],payload.failed)
        c.execute('UPDATE jc_cloud.turns SET status=%s,answer=%s WHERE owner_id=%s AND id=%s',(status,answer,job['owner_id'],job['id']))
    _last_worker=time.monotonic()
    return clean_response({'saved':True})


