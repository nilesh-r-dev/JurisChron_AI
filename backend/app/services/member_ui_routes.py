"""Compatibility routes for original JurisChron UI; member-only storage.
No calls to original owner endpoints, datasets or Learning Studio.
"""
import asyncio
import datetime as dt
import re
from collections import Counter
from pathlib import Path

from fastapi import Request
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartParser, MultiPartException
from backend.app.services import member_workspace as m
from backend.app.services import public_law, shared_knowledge as shared, hybrid_answer as hybrid

PREFIX='/member/ui'


def as_session(s):
    return {**s,'session_id':s['id']}


def as_source(s):
    return {**s,'citation_id':s['label'],'page_number':s['page'] or None,'source_reference':s.get('source_reference') or (f"PDF page {s['page']}" if s['page'] else 'Document text passage')}


def as_turn(t):
    return {**t,'sources':[as_source(s) for s in t['sources']], 'mode':'document' if t['sources'] else 'general','member_turn_id':t['id']}


def as_message(t):
    return {'question':t['question'],'answer':t['answer'],'response':as_turn(t)}


def case_rows(space):
    with space.connect() as c:
        rows=c.execute("""SELECT ca.id, ca.title, ca.created,
              (SELECT COUNT(*) FROM documents d WHERE d.case_id=ca.id) AS document_count,
              (SELECT COUNT(*) FROM (SELECT DISTINCT ch.document_id,ch.page FROM chunks ch JOIN documents d ON d.id=ch.document_id WHERE d.case_id=ca.id AND ch.page>0)) AS page_count
              FROM cases ca ORDER BY ca.created DESC""").fetchall()
    return [{**dict(r),'case_id':r['id'],'case_number':r['title']} for r in rows]


def records(space,case_id):
    with space.connect() as c:
        space.find_case(c,case_id)
        rows=c.execute('SELECT d.id AS document_id,d.filename,ch.page,ch.text,ch.id FROM chunks ch JOIN documents d ON d.id=ch.document_id WHERE d.case_id=? ORDER BY d.created,d.id,ch.page,ch.id',(case_id,)).fetchall()
    groups={}
    for row in rows:
        key=(row['document_id'],row['page'])
        if key not in groups:
            groups[key]={'document_id':row['document_id'],'filename':row['filename'],'file_type':Path(row['filename']).suffix.lower().lstrip('.'),'page_number':row['page'] or None,'source_reference':f"PDF page {row['page']}" if row['page'] else 'Extracted text','lines':[]}
        groups[key]['lines'].append(row['text'])
    return [{**r,'record_number':i+1,'total_lines':len(r['lines'])} for i,r in enumerate(groups.values())]


DATE_RE=re.compile(r'\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}[ /.-](?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)[ ,/.-]+\d{4}|\d{1,2}[/-]\d{1,2}[/-]\d{4})\b',re.I)


def date_iso(s):
    simple=re.sub(r'[, .\-/]+',' ',s.strip())
    formats=('%Y-%m-%d','%d %B %Y','%d %b %Y','%d %m %Y')
    for fmt in formats:
        try:return dt.datetime.strptime(s if fmt=='%Y-%m-%d' else simple,fmt).date().isoformat()
        except ValueError:pass
    return None


def timeline_rows(space,case_id):
    items=[];seen=set()
    for r in records(space,case_id):
        for chunk in r['lines']:
            for match in DATE_RE.finditer(chunk):
                date=date_iso(match.group())
                if date is None:continue
                start=chunk.rfind('\n',0,match.start())+1
                end=chunk.find('\n',match.end())
                if end<0:end=len(chunk)
                start=max(start,match.start()-90);end=min(end,match.end()+220)
                evidence=chunk[start:end].strip()
                key=(date,r['document_id'],r['page_number'],evidence)
                if key in seen:continue
                seen.add(key)
                items.append({'date':date,'date_iso':date,'event':evidence,'source_text':evidence,'source_document':r['filename'],'source_reference':r['source_reference']})
                if len(items)>=500:return sorted(items,key=lambda v:v['date_iso'])
    return sorted(items,key=lambda v:v['date_iso'])


def search_private(space,question):
    terms=set(re.findall(r'\b[\w-]{3,}\b',question.lower()))-{'the','what','which','when','where','about','find','search','please','explain','does','with','from','this','case','judgment','documents','law','tell'}
    if not terms:return []
    best=[]
    with space.connect() as c:
        rows=c.execute('SELECT d.id AS document_id,d.filename,ch.page,ch.text FROM chunks ch JOIN documents d ON d.id=ch.document_id')
        for r in rows:
            words=set(re.findall(r'[\w-]{3,}',r['text'].lower()))
            points=len(terms&words)
            if points:
                best.append((points,dict(r)))
                best.sort(key=lambda x:-x[0]);best=best[:5]
    return [as_source({**r,'label':f'S{i+1}'}) for i,(_,r) in enumerate(best)]


async def upload_bundle(request,space):
    # Reject excessive streaming input before the multipart parser can spool it.
    total=0;limit=m.MAX_ACCOUNT_BYTES+1024*1024
    async def bounded():
        nonlocal total
        async for block in request.stream():
            total+=len(block)
            if total>limit:raise MultiPartException('Combined upload exceeds 100 MiB.')
            yield block
    if not request.headers.get('content-type','').lower().startswith('multipart/form-data'):
        m.problem('Document upload requires multipart files.')
    form=None
    try:
        form=await MultiPartParser(request.headers,bounded(),max_files=20,max_fields=0).parse()
        files=form.getlist('files')
        if not files or len(files)>20 or any(not isinstance(f,UploadFile) for f in files) or len(form.multi_items())!=len(files):
            m.problem('Select 1–20 supported files.')
        prepared=[];total=0
        for f in files:
            name=m.safe_name(f.filename)
            raw=await f.read(m.MAX_FILE+1)
            if not raw or len(raw)>m.MAX_FILE:m.problem('Each document must be nonempty and no larger than 10 MiB.',413)
            total+=len(raw)
            if total>m.MAX_ACCOUNT_BYTES:m.problem('Combined files exceed 100 MiB.',413)
            chunks=await asyncio.to_thread(m.extract,name,raw)
            prepared.append((name,raw,chunks))
        identifier=m.uid();title=Path(prepared[0][0]).stem[:120] or 'New case'
        with space.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            if c.execute('SELECT COUNT(*) FROM cases').fetchone()[0]>=50:m.problem('You have reached the 50-case limit.',409)
            if c.execute('SELECT COALESCE(SUM(size),0) FROM documents').fetchone()[0]+total>m.MAX_ACCOUNT_BYTES:m.problem('Private document storage limit reached (100 MiB).',409)
            c.execute('INSERT INTO cases VALUES (?,?,?)',(identifier,title,m.now()))
            for name,raw,chunks in prepared:
                doc=m.uid()
                c.execute('INSERT INTO documents VALUES (?,?,?,?,?,?)',(doc,identifier,name,len(raw),raw,m.now()))
                c.executemany('INSERT INTO chunks(document_id,page,text) VALUES (?,?,?)',[(doc,page,text) for page,text in chunks])
        return {'status':'ok','case_id':identifier,'total_documents':len(prepared)}
    except MultiPartException as exc:m.problem(str(exc),400)
    finally:
        if form is not None:await form.close()


def install_member_ui_routes(app,for_member,generate_turn,feedback):
    if any(getattr(r,'path','').startswith(PREFIX+'/') for r in app.routes):
        raise RuntimeError('Member UI routes already installed')
    def route(path,method='GET'):
        return app.api_route(PREFIX+path,methods=[method],include_in_schema=False)
    @route('/chat/health')
    def health(request:Request):
        for_member(request);return m.private({'status':'ok','model':m.MODEL})
    @route('/chat/sessions')
    def sessions(request:Request):
        rows=[as_session(s) for s in for_member(request).sessions()]
        return m.private({'sessions':rows,'total':len(rows)})
    @route('/chat/sessions','POST')
    async def new_session(request:Request):
        space=for_member(request);data=await m.read_json(request)
        title=m.text_field(data.get('title','New conversation'),1,100,'Title')
        case_id=data.get('case_id')
        if case_id is not None:case_id=m.text_field(case_id,1,64,'Case ID')
        return m.private(as_session(space.new_session(title,case_id)),201)
    @route('/chat/sessions/{session_id}')
    def session(session_id:str,request:Request):
        data=for_member(request).detail(session_id)
        return m.private({**as_session(data['session']),'messages':[as_message(t) for t in data['turns']]})
    @route('/chat/sessions/{session_id}','PATCH')
    async def rename(session_id:str,request:Request):
        space=for_member(request);data=await m.read_json(request);title=m.text_field(data.get('title'),1,100,'Title')
        with space.connect() as c:
            if not c.execute('UPDATE sessions SET title=? WHERE id=?',(title,session_id)).rowcount:m.problem('Conversation not found.',404)
        return session(session_id,request)
    @route('/chat/sessions/{session_id}','DELETE')
    def delete(session_id:str,request:Request):
        with for_member(request).connect() as c:
            if not c.execute('DELETE FROM sessions WHERE id=?',(session_id,)).rowcount:m.problem('Conversation not found.',404)
        return m.private({'status':'deleted'})
    @route('/chat/memory','POST')
    async def chat(request:Request):
        space=for_member(request);data=await m.read_json(request)
        session_id=m.text_field(data.get('session_id'),1,64,'Session ID')
        question=m.text_field(data.get('question'),1,4000,'Question')
        turn=await generate_turn(space,session_id,question)
        with space.connect() as c:
            c.execute("UPDATE sessions SET title=? WHERE id=? AND title='New conversation'",(question[:95],session_id))
        return m.private(as_turn(turn))
    @route('/turns/{turn_id}/feedback','POST')
    async def rate(turn_id:str,request:Request):return await feedback(turn_id,request)
    @route('/cases')
    def cases(request:Request):return m.private({'cases':case_rows(for_member(request))})
    @route('/cases','POST')
    async def new_case(request:Request):
        space=for_member(request);d=await m.read_json(request)
        item=space.make_case(m.text_field(d.get('title'),1,140,'Case name'));return m.private({'case_id':item['id']},201)
    @route('/cases/{case_id}','DELETE')
    def delete_case(case_id:str,request:Request):
        with for_member(request).connect() as c:
            if not c.execute('DELETE FROM cases WHERE id=?',(case_id,)).rowcount:m.problem('Case not found.',404)
        return m.private({'status':'deleted'})
    @route('/upload-multiple','POST')
    async def upload(request:Request):return m.private(await upload_bundle(request,for_member(request)),201)
    def display_record(row,request):
        if request.query_params.get('record_index')!='1':return row
        # Older UI readers use a single numeric page selector. Explicitly label
        # it as a logical record index, retaining the actual source reference.
        return {**row,'filename':row['filename']+' — '+row['source_reference'],
                'source_filename':row['filename'],'actual_page_number':row['page_number'],
                'source_file_type':row['file_type'],'file_type':'record',
                'page_number':row['record_number'],'paragraph_number':None}
    @route('/document-pages/{case_id}')
    def documents(case_id:str,request:Request):
        return m.private({'pages':[{k:v for k,v in display_record(row,request).items() if k!='lines'} for row in records(for_member(request),case_id)]})
    @route('/document-pages/{case_id}/{number}')
    def document(case_id:str,number:int,request:Request):
        matches=[row for row in records(for_member(request),case_id) if row['record_number']==number]
        if not matches:m.problem('Document record not found.',404)
        return m.private({'results':[display_record(row,request) for row in matches]})
    @route('/documents/{doc_id}','DELETE')
    def delete_doc(doc_id:str,request:Request):
        with for_member(request).connect() as c:
            if not c.execute('DELETE FROM documents WHERE id=?',(doc_id,)).rowcount:m.problem('Document not found.',404)
        return m.private({'status':'deleted'})
    @route('/timeline/{case_id}')
    def timeline(case_id:str,request:Request):return m.private({'timeline':timeline_rows(for_member(request),case_id)})
    @route('/law-library/health')
    def law(request:Request):
        for_member(request)
        counts=shared.counts()
        return m.private({'status':'ok','member_private':True,**counts,'public_sections':counts['starter_public_sections']})
    @route('/judgments/health')
    def judgments(request:Request):
        for_member(request)
        return m.private({'status':'ok','member_private':True,**shared.counts()})
    @route('/advanced/health')
    def advanced(request:Request):
        for_member(request);return m.private({'status':'ok','member_private':True})
    @route('/legal-ask','POST')
    async def research(request:Request):
        for_member(request);d=await m.read_json(request);q=m.text_field(d.get('question'),1,4000,'Question')
        result=await hybrid.legal(q,force=True)
        return m.private({**result,'sources':[as_source(s) for s in result['sources']]})
    @route('/judgments/search','POST')
    async def search(request:Request):
        for_member(request);d=await m.read_json(request);q=m.text_field(d.get('query'),1,4000,'Search')
        result=await asyncio.to_thread(shared.judgments,q)
        # Old UI renders results/matches as well as sources; avoid duplicate excerpts.
        return m.private({**result,'answer':'Public court-record search. Check the complete judgment before relying on excerpts.' if result['results'] else result['answer'],'sources':[]})
    async def explain(q):
        legal=public_law.lookup(q)
        if legal:return {**legal,'sources':[as_source(s) for s in legal['sources']]}
        try:answer=await m.ollama_answer(q,[],[])
        except Exception:m.problem('The AI service is unavailable. Start the local model and try again.',503)
        return {'status':'ok','answer':answer+'\n\nGeneral AI information; not checked against official legal sources.','sources':[]}
    @route('/legal-explain','POST')
    async def legal_explain(request:Request):
        for_member(request);d=await m.read_json(request);q=m.text_field(d.get('question'),1,4000,'Question')
        result=await hybrid.legal(q,force=True)
        return m.private({**result,'sources':[as_source(s) for s in result['sources']]})
    @route('/advanced/multilingual','POST')
    async def language(request:Request):
        for_member(request);d=await m.read_json(request);value=d.get('language');lang={'en':'English','hi':'Hindi','mr':'Marathi'}.get(value) if isinstance(value,str) else None
        if not lang:m.problem('Choose English, Hindi or Marathi.')
        answer=await explain('Respond in '+lang+'. '+m.text_field(d.get('question'),1,3900,'Question'))
        return m.private({**answer,'translation_status':'requested language; not independently verified'})
    @route('/advanced/evaluation/metrics')
    def metrics(request:Request):
        with for_member(request).connect() as c:
            statuses=dict(c.execute('SELECT status,COUNT(*) FROM turns GROUP BY status').fetchall())
            ratings=dict(c.execute('SELECT rating,COUNT(*) FROM feedback GROUP BY rating').fetchall())
        return m.private({'saved_chat_statuses':statuses,'saved_verification_statuses':ratings,'http_metrics':[],'limitation':'Personal saved conversation and feedback counts. Not a model accuracy score. Global performance metrics are not exposed.'})
    @route('/duration/health')
    def duration(request:Request):
        for_member(request);return m.private({'status':'unavailable','quality_status':'Historical duration model is not enabled in private member workspaces.','limitation':'No case duration prediction has been made.'})
