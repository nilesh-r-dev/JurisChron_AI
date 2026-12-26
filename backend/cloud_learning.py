"""Owner-only cloud Learning Studio backed by private knowledge tables.

No user contributions, API secrets in browsers, model-weight training, automatic
publication, or web fetching. Imported and new records use the same library.
"""
import hashlib
import json
import re
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import PurePath
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from starlette.concurrency import run_in_threadpool

from backend.cloud_auth import verified_identity, clean_response
from backend.cloud_chat import db
from backend.cloud_retrieval import extract_bounded, SLOT

router=APIRouter(prefix='/api/learning')
MAX_BYTES=4*1024*1024
MAX_ITEMS=500
MAX_DB=300*1024**2
LOCK=536198249
# SHA-256 of the designated owner's normalized verified email. Keep the
# address out of the client bundle; existing administrator membership is also required.
OWNER_EMAIL_SHA256="aff52f9f7db10adeb8235361bda5eddb9ee01c5076047dff9478696cf0700a74"
MEDIA={'.pdf':'application/pdf','.docx':'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
       '.txt':'text/plain','.md':'text/plain','.csv':'text/plain'}
STOP=set('what who when where why how which tell explain please show about this that the and are was were is of to in for on a an i me my do does can could would you it'.split())

class Input(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)

class Lesson(Input):
    question:str=Field(min_length=4,max_length=1000)
    answer:str=Field(min_length=1,max_length=15000)
    source_note:str=Field(default='',max_length=2000)

class Search(Input):
    question:str=Field(min_length=2,max_length=2000)

class Decision(Input):
    state:Literal['draft','private','published']
    confirm:StrictBool=False
    replace_existing:StrictBool=False

def matches_owner_email(identity):
    email=identity[2]
    return isinstance(email,str) and hashlib.sha256(email.strip().lower().encode("utf-8")).hexdigest()==OWNER_EMAIL_SHA256

def is_owner(c,uid):
    c.execute('SELECT 1 AS ok FROM jc_cloud.workspace_admins WHERE user_id=%s',(uid,))
    return c.fetchone() is not None

@contextmanager
def owner_db(identity):
    if not matches_owner_email(identity):
        raise HTTPException(403,'Learning Studio is reserved for the owner.')
    with db(identity) as c:
        if not is_owner(c,identity[1]):
            raise HTTPException(403,'Learning Studio is reserved for the owner.')
        yield c

def locked(c):
    c.execute('SELECT pg_advisory_xact_lock(%s)',(LOCK,))

def stamp():
    return datetime.now(timezone.utc).isoformat()

def jsonstr(v):
    return json.dumps(v,ensure_ascii=True,separators=(',',':'))

def safe_item(row):
    m=row['studio_metadata']
    result={'id':str(row['id']),'state':{'archived':'private'}.get(row['status'],row['status']),
            'created_at':m.get('created_at'),'updated_at':m.get('updated_at'),
            'original_state':m.get('original_state')}
    if m['kind']=='document':
        result.update(filename=m['filename'],warnings=m.get('warnings',''),sha256=m.get('sha256'))
    else:
        result.update(question=m['question'],answer=m['answer'],source_note=m.get('source_note',''))
    if m.get('website'):
        result['source_url']=m['website'].get('url')
    return result

def get_item(c,uid,kind,ident,lock=False):
    c.execute("""SELECT id,status,title,studio_metadata FROM jc_cloud.knowledge_sources
        WHERE id=%s AND created_by=%s AND studio_metadata->>'kind'=%s"""+(' FOR UPDATE' if lock else ''),
        (ident,uid,kind))
    row=c.fetchone()
    if row is None:raise HTTPException(404,'Learning entry not found.')
    return row

def capacity(c,uid):
    c.execute("SELECT count(*) AS n FROM jc_cloud.knowledge_sources WHERE created_by=%s AND studio_metadata IS NOT NULL",(uid,))
    if c.fetchone()['n']>=MAX_ITEMS:raise HTTPException(409,'Learning Studio item limit reached.')
    c.execute('SELECT pg_database_size(current_database()) AS n')
    if c.fetchone()['n']>=MAX_DB:raise HTTPException(409,'Cloud database storage limit reached.')

def insert_entry(c,uid,kind,title,meta,passages):
    capacity(c,uid)
    ident=str(uuid4())
    now=stamp()
    meta=dict(meta,kind=kind,created_at=now,updated_at=now)
    c.execute("""INSERT INTO jc_cloud.knowledge_sources(id,created_by,title,source_type,status,studio_metadata)
        VALUES(%s,%s,%s,%s,'draft',%s::jsonb)""",
        (ident,uid,title[:500],'lesson' if kind=='lesson' else 'public_reference',jsonstr(meta)))
    chunks=[{'chunk_no':i,'locator':loc,'content':txt} for i,(loc,txt) in enumerate(passages)]
    c.execute("""INSERT INTO jc_cloud.knowledge_chunks(source_id,chunk_no,locator,content)
        SELECT %s::uuid,x.chunk_no,x.locator,x.content FROM jsonb_to_recordset(%s::jsonb) AS x(chunk_no integer,locator text,content text)""",
        (ident,jsonstr(chunks)))
    return ident

@router.get('/access')
def access(identity=Depends(verified_identity)):
    if not matches_owner_email(identity):
        return clean_response({'owner':False})
    with db(identity) as c:
        return clean_response({'owner':is_owner(c,identity[1])})

@router.get('/health')
def health(identity=Depends(verified_identity)):
    with owner_db(identity) as c:
        c.execute("SELECT 1 AS ok FROM information_schema.columns WHERE table_schema='jc_cloud' AND table_name='knowledge_sources' AND column_name='studio_metadata'")
        if not c.fetchone():raise HTTPException(503,'Learning Studio database not ready.')
        return clean_response({'status':'ok','publishing_enabled':False,'website_import_enabled':False})

@router.get('/library')
def library(identity=Depends(verified_identity)):
    with owner_db(identity) as c:
        c.execute("""SELECT id,status,studio_metadata FROM jc_cloud.knowledge_sources
            WHERE created_by=%s AND studio_metadata->>'kind' IN ('document','lesson')
            ORDER BY created_at DESC,id LIMIT %s""",(identity[1],MAX_ITEMS))
        docs,lessons=[],[]
        for r in c.fetchall():
            (docs if r['studio_metadata']['kind']=='document' else lessons).append(safe_item(r))
        return clean_response({'documents':docs,'lessons':lessons})

@router.get('/documents/{ident}/passages')
def passages(ident:UUID,offset:int=Query(default=0,ge=0,le=20000),identity=Depends(verified_identity)):
    with owner_db(identity) as c:
        item=get_item(c,identity[1],'document',ident)
        c.execute('SELECT count(*) AS n FROM jc_cloud.knowledge_chunks WHERE source_id=%s',(ident,))
        n=c.fetchone()['n']
        c.execute("""SELECT chunk_no AS rowid,locator AS location,content AS text FROM jc_cloud.knowledge_chunks
            WHERE source_id=%s ORDER BY chunk_no LIMIT 25 OFFSET %s""",(ident,offset))
        return clean_response({'document':safe_item(item),'passages':c.fetchall(),'total':n,'offset':offset})

@router.post('/lessons')
def teach(payload:Lesson,identity=Depends(verified_identity)):
    with owner_db(identity) as c:
        locked(c)
        meta={'question':payload.question,'question_key':' '.join(payload.question.casefold().split()).rstrip(' ?!.'),
              'answer':payload.answer,'source_note':payload.source_note}
        ident=insert_entry(c,identity[1],'lesson',payload.question,meta,[('Owner teaching entry','Question: '+payload.question+'\nAnswer: '+payload.answer)])
        return clean_response({'id':ident,'state':'draft'},201)

@router.patch('/library/{kind}/{ident}')
def decide(kind:Literal['document','lesson'],ident:UUID,payload:Decision,identity=Depends(verified_identity)):
    with owner_db(identity) as c:
        locked(c)
        row=get_item(c,identity[1],kind,ident,True)
        if payload.state=='published':
            raise HTTPException(409,'Shared publication will be enabled after retrieval and isolation tests.')
        status='archived' if payload.state=='private' else 'draft'
        m=dict(row['studio_metadata'],updated_at=stamp())
        c.execute("""UPDATE jc_cloud.knowledge_sources SET status=%s,published_at=NULL,studio_metadata=%s::jsonb
            WHERE id=%s AND created_by=%s""",(status,jsonstr(m),ident,identity[1]))
        return clean_response({'id':str(ident),'state':payload.state})

@router.delete('/library/{kind}/{ident}')
def remove(kind:Literal['document','lesson'],ident:UUID,identity=Depends(verified_identity)):
    with owner_db(identity) as c:
        locked(c)
        get_item(c,identity[1],kind,ident,True)
        c.execute('DELETE FROM jc_cloud.knowledge_sources WHERE id=%s AND created_by=%s',(ident,identity[1]))
        return clean_response({'deleted':True})

def authorize(identity):
    with owner_db(identity):pass

def store_upload(identity,filename,digest,data,media):
    # No database transaction is held while the isolated extractor works.
    authorize(identity)
    if not SLOT.acquire(blocking=False):raise HTTPException(429,'Document extraction is busy.')
    try:
        extracted=extract_bounded(data,media)
    finally:SLOT.release()
    if extracted['index_status'] not in ('ready','partial') or not extracted['chunks']:
        raise HTTPException(422,'No readable text could be extracted.')
    warnings='Only extracted text is stored. Keep the original file separately.'
    if extracted['index_status']=='partial':warnings+=' Some pages or text could not be indexed; review before sharing.'
    pieces=[(f"Page {p['page_no']}" if p.get('page_no') else 'Text passage '+str(i+1),p['content']) for i,p in enumerate(extracted['chunks'])]
    with owner_db(identity) as c:
        locked(c)
        c.execute("""SELECT id FROM jc_cloud.knowledge_sources WHERE created_by=%s
            AND studio_metadata->>'kind'='document' AND studio_metadata->>'sha256'=%s LIMIT 1""",(identity[1],digest))
        found=c.fetchone()
        if found:return clean_response({'id':str(found['id']),'duplicate':True})
        ident=insert_entry(c,identity[1],'document',filename,{'filename':filename,'sha256':digest,'warnings':warnings},pieces)
        return clean_response({'id':ident,'duplicate':False,'passages':len(pieces),'warnings':[warnings]},201)

@router.post('/documents')
async def upload(request:Request,filename:str=Query(min_length=1,max_length=250),identity=Depends(verified_identity)):
    # Validate identity and owner role before reading even one byte.
    await run_in_threadpool(authorize,identity)
    if re.search(r'[\x00-\x1f\x7f/\\]',filename):
        raise HTTPException(422,'Invalid filename.')
    media=MEDIA.get(PurePath(filename).suffix.lower())
    if not media:raise HTTPException(415,'Use PDF, DOCX, TXT, Markdown or CSV.')
    if request.headers.get('content-type','').split(';')[0]!='application/octet-stream':
        raise HTTPException(415,'Expected raw document bytes.')
    declared=request.headers.get('content-length')
    if declared and (not declared.isdecimal() or int(declared)>MAX_BYTES):
        raise HTTPException(413,'Maximum cloud learning file size is 4 MiB.')
    buf=bytearray()
    async for part in request.stream():
        if len(buf)+len(part)>MAX_BYTES:raise HTTPException(413,'Maximum cloud learning file size is 4 MiB.')
        buf.extend(part)
    if not buf:raise HTTPException(422,'Empty document.')
    return await run_in_threadpool(store_upload,identity,filename,hashlib.sha256(buf).hexdigest(),bytes(buf),media)

def query_words(q):
    return list(dict.fromkeys(w for w in re.findall(r'[^\W_]+',q.casefold()) if w not in STOP and len(w)<=80))[:24]

@router.post('/chat')
def ask(payload:Search,identity=Depends(verified_identity)):
    with owner_db(identity) as c:
        uid=identity[1]
        key=' '.join(payload.question.casefold().split()).rstrip(' ?!.')
        c.execute("""SELECT id,studio_metadata,status FROM jc_cloud.knowledge_sources
            WHERE created_by=%s AND studio_metadata->>'kind'='lesson'
            AND studio_metadata->>'question_key'=%s ORDER BY created_at DESC,id LIMIT 1""",(uid,key))
        match=c.fetchone()
        if match:
            item=safe_item(match)
            return clean_response({'answer':item['answer'],'state':item['state'],'sources':[]})
        words=query_words(payload.question)
        if not words:return clean_response({'answer':'Enter a specific topic to search your saved knowledge.','sources':[]})
        # Lexemes are bound as values; quote_literal prevents tsquery syntax injection.
        c.execute("""WITH q AS (SELECT string_agg(quote_literal(t),' | ')::tsquery AS query FROM unnest(%s::text[]) t)
            SELECT s.title,s.status,k.locator,left(k.content,3000) AS text
            FROM jc_cloud.knowledge_sources s JOIN jc_cloud.knowledge_chunks k ON k.source_id=s.id CROSS JOIN q
            WHERE s.created_by=%s AND s.studio_metadata->>'kind' IN ('document','lesson') AND k.search_vector @@ q.query
            ORDER BY ts_rank_cd(k.search_vector,q.query,32) DESC,s.id,k.chunk_no LIMIT 8""",(words,uid))
        rows=c.fetchall()
        sources=[{'citation_id':'S'+str(i+1),'filename':r['title'],'source_reference':r['locator'],'text':r['text']} for i,r in enumerate(rows)]
        answer='Matching passages from your saved Learning Studio knowledge. Review the source text before relying on it.' if sources else 'No matching saved knowledge passage was found. Try a specific term.'
        return clean_response({'answer':answer,'sources':sources})
