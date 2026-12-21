"""Owner case report + follow-up routing. Existing auth and member routes untouched."""
import asyncio, contextvars, inspect, json, logging, os, re, sqlite3
from contextlib import closing
from pathlib import Path
from uuid import UUID, uuid4
from fastapi import HTTPException
from fastapi.responses import FileResponse
from starlette.routing import Match

LOG=logging.getLogger(__name__)
VERSION=3
from backend.app.services import case_grounding as grounding
CANONICAL='Summarize this case in simple language.'
REPORT=re.compile(r'(?:(?:please |kindly )?(?:generate|make|create|prepare|export|download|save|send me|give me) (?:a |the |this |my )?(?:case |document |summary )?(?:pdf(?: (?:report|file))?|report(?: (?:as|in) pdf)?)(?: (?:for|of) (?:this|the|my|above|selected) case)?(?: please)?|(?:case )?pdf(?: report)?)',re.I)
OVERVIEW=re.compile(r'(?:(?:please |now |so )?(?:what happen(?:ed|s)?(?: (?:in|to|with))? (?:the |this |that |my |above |previous |selected |uploaded )*(?:case|document|file|record)|(?:summari[sz]e|explain|describe|tell me about) (?:the |this |that |my |above |previous |selected |uploaded )*(?:case|document|file|record)(?: in (?:simple|plain|easy) (?:language|words|english))?|give me (?:a )?(?:case summary|summary of (?:this|the) case)))',re.I)
FOLLOW=re.compile(r'(?:what|what is (?:this|that|it)|what happened(?: here)?|(?:please )?(?:explain|describe|tell me)(?: (?:me|it|this|that|more|again|about this|about it|the above))*(?: in (?:a )?(?:simple|easy|plain) (?:way|words|language))?|(?:the )?above (?:question|case|answer|document)|i (?:can not|cannot|can.t|don.t|do not) understand(?:[, ]+(?:please )?explain(?: it| me)?(?: in (?:a )?simple (?:way|words|language))?)?)',re.I)
SESSION=contextvars.ContextVar('jc_owner_case_session',default=None)
def normalized(q):
    return ' '.join(str(q).strip().split()).strip(' .!?')
def is_report(q):return bool(REPORT.fullmatch(normalized(q)))
def is_overview(q):return bool(OVERVIEW.fullmatch(normalized(q)))
def is_follow(q):return bool(FOLLOW.fullmatch(normalized(q)))
# A selected-case procedural question is not an unscoped law/general query.
STATUS_TERM=re.compile(r'\b(?:resolv(?:ed|e|es|ution)|settled|settlement|dispos(?:ed|al)|closed|pending|concluded|completed|decided|dismiss(?:ed|al)|final (?:judg(?:e)?ment|decision|order|verdict|finding)|verdict|outcome|(?:current|latest|case|procedural) status)\b',re.I)
CASE_TERM=re.compile(r'\b(?:case|matter|dispute|proceedings|claim|suit)\b',re.I)
BARE_STATUS=re.compile(r'(?:what (?:is|was) (?:the )?(?:current |latest |procedural )?status|(?:is|was|has) (?:it|this|that) (?:been )?(?:resolved|settled|closed|decided|disposed of|pending|dismissed)|(?:resolved|settled|closed|pending|decided)(?: or not)?|(?:any|is there (?:a|any)|was there (?:a|any)) (?:final )?(?:judg(?:e)?ment|decision|order|verdict|settlement)|(?:what (?:did|has) (?:the )?court (?:decide|decided))|(?:why (?:is |was )?(?:it |this |the case )?(?:still )?(?:pending|unresolved|not resolved)))',re.I)
WHY_STATUS=re.compile(r'(?:why|why\?|why so|why not|why is that|tell me why|so tell why|so why|explain why|can you explain why)',re.I)
# Match only a status question, not requests for advice on how to settle a dispute.
def is_status(q):
    text=normalized(q)
    if re.match(r'(?i)^(?:how (?:can|could|do|should|to)|what (?:can|should) (?:i|we)|help me|give me steps)',text) or re.search(r'(?i)\b(?:section|article|statute|ipc|bns|bnss|punishment|which law|what does (?:the )?(?:indian )?law)\b',text):return False
    return bool(BARE_STATUS.fullmatch(text) or CASE_TERM.search(text) and STATUS_TERM.search(text))

def last_status_data(history):
    for q,data in history:
        if is_report(q):continue
        return data if data.get('action')=='case_status' and usable(data) else None
    return None

def previous_status(history):
    # Only the immediately preceding substantive user topic; report operations
    # do not erase it. Ignore status-failure replies, but not unrelated topics.
    for q,data in history:
        if is_report(q):continue
        return is_status(q) or (data.get('action')=='case_status' and bool(WHY_STATUS.fullmatch(normalized(q))))
    return False

# Evidence classification is deliberately conservative. It never treats a word
# like "settlement" in an allegation, an unsigned proposal or a scheduled
# hearing as proof of resolution.
NEG_OUTCOME=re.compile(r'\b(?:no (?:final |signed |binding )*(?:judg(?:e)?ment|finding|decision|order|settlement|award|disposal|conclusion)|not (?:yet |been )*(?:resolved|settled|disposed of|decided|closed)|(?:remains?|still) unresolved|(?:absence|lack) of (?:a )?(?:final |signed )*(?:judg(?:e)?ment|order|settlement))\b',re.I)
ONGOING=re.compile(r'\b(?:case|matter|proceedings|suit)\s+(?:is |was |remains? |still )*(?:pending|ongoing|unresolved|adjourned)|\b(?:further|next|subsequent) hearing\b|\b(?:listed|fixed|scheduled|adjourned|posted)\s+(?:the (?:case|matter) )?(?:for|to)\s+(?:a |the )?(?:further|next|subsequent)\b|\b(?:case (?:position|status)|status)\s*[:–-]\s*(?:pending|ongoing)\b|\bhearing\s+(?:is |was )?(?:scheduled|adjourned)\b',re.I)
OUTCOME=re.compile(r'\b(?:court|tribunal|judge)\s+(?:has |had |thereupon )?(?:dismissed|disposed of|finally decided|allowed|rejected)\s+(?:the |this )?(?:case|suit|petition|appeal|complaint|application|claim)\b|\b(?:case|matter|suit|petition|appeal|complaint)\s+(?:has been |was |is |stood )?(?:finally )?(?:dismissed|disposed of|closed|settled|decided)\b|\b(?:final (?:judg(?:e)?ment|order|decision)|signed settlement)\s+(?:has been |was |is )?(?:delivered|pronounced|passed|entered|recorded|executed|signed)\b|\b(?:case (?:position|status)|status)\s*[:–-]\s*(?:disposed of|dismissed|closed|settled|resolved)\b',re.I)
QUALIFIED=re.compile(r'\b(?:claims?|alleges?|asserts?|contends?|requests?|seeks?|prays?|proposes?|proposed|may|might|could|would|should|if|whether|expected|not|never|no|unsigned|draft|subject to)\b',re.I)
PROCEDURAL=re.compile(r'\b(?:hearing|court reviewed|procedural|court directed|documents submitted|written repl(?:y|ies)|court order|case position|judge|tribunal)\b',re.I)
def status_evidence(data):
    selected=[]
    for ix,src in enumerate(sources_of(data),1):
        text=' '.join(str(src.get('text') or src.get('excerpt') or src.get('quote')).split())
        if not text:continue
        # Whole sentences retain negation and qualifications. Locate useful
        # sentences but retain the original source metadata and full excerpt.
        bits=re.split(r'(?<=[.!?])\s+(?=[A-Z0-9])',text)
        matches=[]
        for bit in bits:
            if NEG_OUTCOME.search(bit):matches.append((4,'no_final',bit))
            elif ONGOING.search(bit):matches.append((3,'ongoing',bit))
            elif OUTCOME.search(bit) and not QUALIFIED.search(bit):matches.append((5,'disposition',bit))
            elif PROCEDURAL.search(bit):matches.append((1,'procedure',bit))
        if not matches:continue
        score,kind,quote=max(matches,key=lambda x:x[0])
        label=str(src.get('citation_id') or src.get('label') or 'S'+str(ix)).strip('[]')
        # Never trust a malformed citation marker embedded in an uploaded record.
        if not re.fullmatch(r'S\d+',label,re.I):label='S'+str(ix)
        quote=quote[:700].rstrip() + ('…' if len(quote)>700 else '')
        selected.append((score,ix,kind,quote,{**src,'citation_id':label,'label':label}))
    return selected

def status_response(data,case,ask_why=False):
    evidence=status_evidence(data)
    # Preserve useful competing evidence, rather than assuming a final outcome
    # merely because the source containing it was retrieved first.
    kinds={kind for _,_,kind,_,_ in evidence}
    final='disposition' in kinds
    ongoing=bool(kinds&{'ongoing','no_final'})
    # Prioritize strong evidence and include one ongoing/negative passage if
    # there is a possible disposition. Order ties by source order, newest
    # procedural item in typical chronological overview preferred.
    ranked=sorted(evidence,key=lambda x:(x[0],x[1]),reverse=True)
    chosen=[]
    for kind in ('disposition','no_final','ongoing'):
        item=next((x for x in ranked if x[2]==kind),None)
        if item:chosen.append(item)
    for item in ranked:
        if item not in chosen and len(chosen)<3:chosen.append(item)
    if final and ongoing:
        conclusion='**The retrieved records include both procedural/pending information and a recorded disposition.** They do not establish a single current case status.'
        explanation='A later, complete dated court order or signed settlement is needed to establish which record governs and whether there were further proceedings.'
    elif final:
        conclusion='**The retrieved record describes a case disposition.** It is recorded information, not independent confirmation of the current case status.'
        explanation='Verify the complete final order or signed settlement and any subsequent proceedings before treating the case as conclusively resolved.'
    elif ongoing:
        conclusion='**The retrieved records do not establish that this case was resolved.** They describe further proceedings or the absence of a recorded final outcome.'
        explanation='A further hearing or pending entry is not a final judgment. The retrieved passages do not establish a later final order or settlement, so the current status cannot be confirmed.'
    else:
        conclusion='**The current resolution status is not established by the retrieved passages.**'
        explanation='The available excerpts do not establish a final order, signed settlement, or disposal of the case. Additional records may exist.'
    if ask_why:
        conclusion='**Why the case status cannot be conclusively confirmed:**' if not final or ongoing else '**Why the record is described as a disposition:**'
    lines=[conclusion,'']
    if chosen:
        lines.append('**What the uploaded records say**')
        for _,_,_,quote,src in chosen:
            lines.append('- '+quote+' ['+src['citation_id']+']')
        lines.append('')
    lines.extend([explanation,'','This is limited to the retrieved excerpts; it is not a live court-status check.'])
    sources=[x[4] for x in chosen]
    if not sources:
        sources=sources_of(data)[:4]
    return {'status':'retrieved','answer':'\n'.join(lines),'sources':sources,'mode':'auto','action':'case_status','sections':[],'effective_question':'Is the selected case resolved?','retained_case_id':case}


def uid(value):
    if value is None:return None
    try:return str(UUID(str(value)))
    except (ValueError,TypeError,AttributeError):return None

def read_session(session_id):
    """Only read the existing owner DB and this authenticated request's session."""
    if not session_id:return None
    try:
        from backend.app.services.hybrid_feedback import db_path
        path=Path(db_path())
        if not path.is_file():return None
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=4)) as c:
            row=c.execute('SELECT case_id FROM chat_sessions WHERE id=?',(str(session_id),)).fetchone()
            if not row:return None
            case=uid(row[0])
            history=[]
            if case:
                rows=c.execute('SELECT question,response_json FROM chat_turns WHERE session_id=? ORDER BY id DESC LIMIT 30',(str(session_id),)).fetchall()
                for q,raw in rows:
                    try:data=json.loads(raw)
                    except (TypeError,ValueError):continue
                    if isinstance(data,dict):
                        # A previously stored case mismatch is never usable evidence.
                        recorded=data.get('retained_case_id') or data.get('case_id')
                        if recorded and uid(recorded)!=case:continue
                        history.append((str(q),data))
            return (case,tuple(history))
    except (sqlite3.Error,OSError,ImportError):
        LOG.warning('Owner case history unavailable')
        return None

def sources_of(data):
    if not isinstance(data,dict):return []
    rows=list(data.get('sources') or []) if isinstance(data.get('sources'),list) else []
    for sec in data.get('sections') or []:
        if isinstance(sec,dict) and isinstance(sec.get('data'),dict) and isinstance(sec['data'].get('sources'),list):
            rows.extend(sec['data']['sources'])
    out=[];seen=set()
    for s in rows:
        if not isinstance(s,dict):continue
        text=s.get('text') or s.get('excerpt') or s.get('quote')
        if not isinstance(text,str) or not text.strip():continue
        # Public statutes and global teaching entries are not private case evidence.
        if s.get('source_kind') in ('public_statute','learned_knowledge','public_law','website') or str(s.get('document_id','')).startswith(('public-law:','learning:')):continue
        filename=str(s.get('filename') or s.get('source_filename') or s.get('title') or '')
        if not filename:continue
        loc=str(s.get('source_reference') or s.get('location') or '')
        page=s.get('page_number') or s.get('page')
        key=(filename,loc,str(page),text)
        if key in seen:continue
        seen.add(key);out.append(s)
    return out

def usable(data):
    return (isinstance(data,dict) and data.get('status') in ('ok','retrieved','draft')
        and bool(sources_of(data)) and isinstance(data.get('answer'),str) and bool(data['answer'].strip()))
def prior_summary(history):
    for q,data in history:
        if is_report(q) or is_status(q) or data.get('action')=='case_status':continue
        if (is_overview(q) or is_overview(data.get('effective_question',''))) and usable(data):return data
    return None
def contextual_follow(history):
    # Report messages are operations, not changes of topic, including old failures.
    for q,data in history:
        if is_report(q):
            continue
        if is_overview(q) or is_overview(data.get('effective_question','')):return True
        if is_follow(q) and data.get('status')=='clarification_required':continue
        return bool(sources_of(data))
    return False

def validated_copy(req,case):
    # Use the existing Pydantic schema (UUID coercion, validation).
    data=req.model_dump(mode='python')
    data['question']=CANONICAL
    if 'case_id' not in data:raise ValueError('No case_id field on chat request')
    data['case_id']=case
    if 'previous_question' in data:data['previous_question']=None
    if 'mode' in data:data['mode']='auto'
    if 'input_language' in data:data['input_language']='en'
    # A report summarizes the selected case, not a previous comparison.
    for k in ('compare_case_id','source_document_id_a','source_document_id_b','source_document_id','selected_document_id','document_id'):
        if k in data and data[k] is not None and k in ('compare_case_id','source_document_id_a','source_document_id_b'):
            data[k]=None
    return type(req).model_validate(data)

def case_response(data,case):
    return {**data,'effective_question':CANONICAL,'retained_case_id':case}

def error(text,status='clarification_required',case=None):
    return {'status':status,'answer':text,'sources':[],'mode':'auto','action':'case_report' if status!='clarification_required' else 'conversation','sections':[],'retained_case_id':case}

def route_for(app,path,method):
    matches=[r for r in app.routes if getattr(r,'path',None)==path and method in (getattr(r,'methods',None) or set()) and hasattr(r,'dependant')]
    if len(matches)!=1:raise RuntimeError('Expected existing '+method+' '+path+' exactly once')
    return matches[0]
def request_data(args,kwargs):
    return next((x for x in (*args,*kwargs.values()) if isinstance(getattr(x,'question',None),str)),None)
def replace(args,kwargs,old,new):
    return tuple(new if x is old else x for x in args),{k:new if v is old else v for k,v in kwargs.items()}
async def invoke(fn,*args,**kwargs):
    if inspect.iscoroutinefunction(fn):return await fn(*args,**kwargs)
    result=await asyncio.to_thread(fn,*args,**kwargs)
    return await result if inspect.isawaitable(result) else result

def save_report(directory,case,data):
    from backend.app.services.member_case_answers import render_report
    raw=sources_of(data)
    # Renumber for the renderer only if absent; preserve existing answer citations.
    sources=[]
    for i,s in enumerate(raw,1):
        ident=str(s.get('citation_id') or s.get('label') or 'S'+str(i)).strip('[]')
        filename=str(s.get('filename') or s.get('source_filename') or s.get('title'))[:500]
        loc=str(s.get('source_reference') or s.get('location') or '')[:300]
        if loc:filename+=' | '+loc
        text=str(s.get('text') or s.get('excerpt') or s.get('quote'))
        sources.append({'label':ident,'filename':filename,'page':s.get('page_number') or s.get('page'),'text':text})
    # The existing renderer escapes markup; reports are source-based, not court findings.
    pdf=render_report('Selected case '+case,data['answer'],sources)
    if not pdf.startswith(b'%PDF-'):raise ValueError('PDF renderer returned invalid content')
    directory.mkdir(parents=True,exist_ok=True)
    report_id=str(uuid4())
    path=directory/(report_id+'.pdf')
    with path.open('xb') as f:f.write(pdf)
    return report_id

def install_owner_case_flow(app,directory):
    chat=route_for(app,'/chat','POST')
    if getattr(chat.dependant.call,'_jc_owner_case_flow',False):return
    memory=route_for(app,'/chat/memory','POST')
    original_chat=chat.dependant.call
    original_memory=memory.dependant.call
    directory=Path(directory)/'owner_case_reports'
    # Reuse the existing download URL, validation and authentication gate.
    # Catch only reports in the new directory; all old reports use the old handler.
    sample=str(uuid4())
    scope={'type':'http','path':'/chat/reports/'+sample+'.pdf','root_path':'','method':'GET'}
    download=None;param=None
    for route in app.routes:
        if not hasattr(route,'dependant'):continue
        match,child=route.matches(scope)
        if match==Match.FULL:
            if not str(getattr(route,'path','')).startswith('/chat/reports/'):raise RuntimeError('Unexpected existing report download route')
            matches=[k for k,v in child.get('path_params',{}).items() if str(v) in (sample,sample+'.pdf')]
            if len(matches)!=1:raise RuntimeError('Report id parameter not recognized')
            download=route;param=matches[0];break
    def file_for(value):
        rid=uid(str(value).removesuffix('.pdf'))
        if rid is None:return None
        path=directory/(rid+'.pdf')
        if not path.is_file() or path.is_symlink():return None
        return FileResponse(path,media_type='application/pdf',filename='JurisChron_case_report.pdf',headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})
    if download is not None:
        old_download=download.dependant.call
        # FastAPI may cache whether its original endpoint was sync or async.
        # Match the original callable to avoid returning an unawaited coroutine.
        if inspect.iscoroutinefunction(old_download):
            async def report_download(*args,**kwargs):
                response=file_for(kwargs.get(param))
                if response is not None:return response
                return await old_download(*args,**kwargs)
        else:
            def report_download(*args,**kwargs):
                response=file_for(kwargs.get(param))
                if response is not None:return response
                return old_download(*args,**kwargs)
        download.dependant.call=report_download
    else:
        @app.get('/chat/reports/{report_id}.pdf',include_in_schema=False)
        def report_download(report_id:UUID):
            response=file_for(report_id)
            if response is None:raise HTTPException(404,'Report not found')
            return response
    async def memory_wrapper(*args,**kwargs):
        req=request_data(args,kwargs)
        state=await asyncio.to_thread(read_session,getattr(req,'session_id',None)) if req else None
        marker=SESSION.set(state)
        try:return await invoke(original_memory,*args,**kwargs)
        finally:SESSION.reset(marker)
    async def chat_wrapper(*args,**kwargs):
        req=request_data(args,kwargs)
        if req is None:return await invoke(original_chat,*args,**kwargs)
        q=req.question
        report=is_report(q)
        overview=is_overview(q)
        follow=is_follow(q)
        status=is_status(q)
        why=bool(WHY_STATUS.fullmatch(normalized(q)))
        mode=getattr(req,'mode','auto') or 'auto'
        if not (report or overview or follow or status or why) and grounding.independent(q,mode):
            return await invoke(original_chat,*args,**kwargs)
        state=SESSION.get()
        if state is None and getattr(req,'session_id',None):
            state=await asyncio.to_thread(read_session,req.session_id)
        supplied=uid(getattr(req,'case_id',None))
        history=state[1] if state else ()
        stored=state[0] if state else None
        if state is not None and supplied and stored!=supplied:
            return error('The selected case does not match this conversation. Start a new chat to change the case.')
        case=stored if state is not None else supplied
        if not case:
            if report:return error('Select a case containing uploaded documents and ask me to generate its report.')
            if status and CASE_TERM.search(normalized(q)):return error('Select the case you want me to check, and I can review its recorded status.')
            if overview:return error('Select the case you want me to explain, then ask your question again.')
            return await invoke(original_chat,*args,**kwargs)
        # "Why?" after a status question remains a status question, even if
        # the old backend replied with an error before this upgrade.
        status_follow=(why or follow) and previous_status(history)
        if status or status_follow:
            previous=prior_summary(history)
            # Read ALL extracted records for the selected case instead of
            # trusting the top ten overview passages to contain the disposition.
            data=last_status_data(history) if status_follow else None
            if not usable(data):
                try:
                    passages=await asyncio.to_thread(grounding.read_records,case)
                    if passages:data={'status':'retrieved','answer':'Selected case records','sources':passages}
                except (FileNotFoundError,ValueError,TypeError,OSError,ImportError):
                    LOG.info('Full case records unavailable; retain the proven overview fallback')
            if not usable(data) and (not status_follow or previous is None):
                try:
                    modified=validated_copy(req,case)
                    a,k=replace(args,kwargs,req,modified)
                    data=await invoke(original_chat,*a,**k)
                except (ValueError,TypeError):
                    LOG.warning('Selected case overview could not be retrieved')
            if not usable(data):data=previous
            if not usable(data):
                return error('I could not retrieve a source-linked overview for this selected case. I cannot determine whether it was resolved without the case records.','no_sources',case)
            return status_response(data,case,ask_why=status_follow or why)
        # A single generic evidence path for every non-operation case query.
        # It uses the immutable case id from this request/session, and reads only
        # that case's extracted records. It never asks the legacy failing
        # retrieval route to identify a party, invoice, date or other fact.
        previous_evidence=next((d for old_q,d in history if not is_report(old_q)),{})
        use_evidence_follow=follow and previous_evidence.get('action')=='case_evidence'
        if not (report or overview) and (not (follow or why) or use_evidence_follow):
            try:passages=await asyncio.to_thread(grounding.read_records,case)
            except (FileNotFoundError,ValueError,TypeError,OSError,ImportError):
                LOG.info('Saved case passages are unavailable; try same-session source snapshot')
                passages=[]
            cached=False
            if not passages:
                previous=prior_summary(history)
                if previous:
                    # Only same-case history selected by read_session; no reuse
                    # of arbitrary model claims or other session records.
                    candidates=sources_of(previous)
                    passages=[{**x,'citation_id':str(x.get('citation_id') or x.get('label') or f'S{i}').strip('[]'),
                                  'label':str(x.get('citation_id') or x.get('label') or f'S{i}').strip('[]'),
                                  'text':str(x.get('text') or x.get('excerpt') or x.get('quote')),
                                  'case_id':case} for i,x in enumerate(candidates,1)]
                    cached=bool(passages)
            if grounding.is_case_query(q,mode,passages,history,is_report):
                query=grounding.query_for(q,history,is_report)
                if not passages:
                    return error('I could not read the extracted evidence for this selected case. Re-index its uploaded documents or open its Case Library entry. No other case was searched.','no_sources',case)
                result=await grounding.answer(q,query,passages,case)
                if cached:
                    result['answer']+='\n\nScope: previously retrieved excerpts from this same conversation; the full saved pages were unavailable.'
                return result
            # A truly independent question remains handled by the original
            # assistant. If that route fails because the case was retained,
            # clarify scope rather than falsely reporting a missing case.
            original=await invoke(original_chat,*args,**kwargs)
            if isinstance(original,dict) and original.get('status')=='unavailable' and 'case records are unavailable' in str(original.get('answer','')).casefold():
                return grounding.result('The selected case is retained, but this question does not match a readable passage in its records. Ask about a specific record, person, or event, or use General conversation for an unrelated topic.',[],case,grounding.query_for(q,history,is_report),'not_found')
            return original
        if why:
            if contextual_follow(history):
                return error('Do you mean why this case was filed, or why its resolution cannot yet be confirmed?',case=case)
            return await invoke(original_chat,*args,**kwargs)
        if follow and not overview and not report and not contextual_follow(history):
            # Don't reset an unrelated topic or override a genuine legal follow-up.
            return await invoke(original_chat,*args,**kwargs)
        previous=prior_summary(history)
        # A report uses a source-linked overview from the same saved case, if available.
        # Without one, freshly retrieve the overview through the proven original chat.
        if report and previous is not None:
            data=previous
        else:
            try:modified=validated_copy(req,case)
            except (ValueError,TypeError):
                return error('Could not establish the selected case in the current request.',case=case)
            a,k=replace(args,kwargs,req,modified)
            data=await invoke(original_chat,*a,**k)
            if not report:
                if usable(data):return case_response(data,case)
                if previous is not None:
                    return case_response({**previous,'answer':'From the previously retrieved passages in this same case:\n\n'+previous['answer']},case)
                return data
        if not usable(data):
            return error('No readable source-linked overview is available for this case. Upload or re-index its documents and try again.','no_sources',case)
        try:report_id=await asyncio.to_thread(save_report,directory,case,data)
        except Exception as exc:
            LOG.exception('Owner case PDF rendering failed (%s)',type(exc).__name__)
            return error('The case was retrieved, but the PDF renderer could not save the report. Your documents are unchanged.','unavailable',case)
        return {'status':'report_ready','answer':'Your source-based case PDF is ready. [Download PDF](/chat/reports/'+report_id+'.pdf)\n\nThe report includes the retrieved case overview and supporting passages; it is not an independent court finding.','sources':sources_of(data),'mode':'auto','action':'case_report','sections':[],'effective_question':CANONICAL,'retained_case_id':case}
    chat_wrapper._jc_owner_case_flow=True
    memory.dependant.call=memory_wrapper
    chat.dependant.call=chat_wrapper
