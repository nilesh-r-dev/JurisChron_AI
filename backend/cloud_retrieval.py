"""Index a verified user's immutable file and retrieve only from their selected case."""
import base64
import hashlib
import json
import subprocess
import sys
import threading
from pathlib import Path
from uuid import UUID
from fastapi import APIRouter,Depends,HTTPException
from pydantic import BaseModel,ConfigDict,Field
from backend.cloud_auth import verified_identity,clean_response
from backend.cloud_workspace import rpc,validate_metadata,storage_request
from backend.cloud_schema import connect_database

router=APIRouter(prefix='/api/member')
SLOT=threading.BoundedSemaphore(1)
WORKER=Path(__file__).with_name('cloud_extract.py')
class SearchInput(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    question:str=Field(default='',max_length=500)
    overview:bool=False

def verified_session_id(token,uid):
    # verified_identity has already validated this exact token with Supabase Auth;
    # additionally check its session id against auth.sessions in the write transaction.
    try:
        b=token.split('.')[1];claims=json.loads(base64.urlsafe_b64decode(b+'='*(-len(b)%4)))
        if str(UUID(claims['sub']))!=uid: raise ValueError()
        return str(UUID(claims['session_id']))
    except (ValueError,KeyError,IndexError,TypeError):
        raise HTTPException(401,'Verified active session required') from None

def extract_bounded(data,media):
    try:
        p=subprocess.run([sys.executable,'-I',str(WORKER),media],input=data,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                         timeout=65 if media in ('image/jpeg','image/png','image/webp') else 20,check=True,
                         env={'PATH':'/usr/bin:/bin','PYTHONIOENCODING':'utf-8','OMP_THREAD_LIMIT':'1','OMP_NUM_THREADS':'1'},cwd='/tmp')
        if len(p.stdout)>2000000:raise ValueError()
        result=json.loads(p.stdout)
        if result['index_status'] not in ('ready','partial','no_text','failed') or not isinstance(result['chunks'],list):raise ValueError()
        return result
    except (subprocess.SubprocessError,OSError,ValueError,TypeError,KeyError):
        return {'index_status':'failed','chunks':[]}

def save_index(uid,sid,doc_id,sha,result):
    try:
        # Server-only PostgreSQL connection; the private function checks ownership,
        # active session, file existence, hash and quotas in the same transaction.
        with connect_database() as conn:
            with conn.cursor() as cur:
                cur.execute("SET LOCAL statement_timeout='8s'")
                cur.execute('SELECT jc_auth_internal.jc_store_extracted(%s::uuid,%s::uuid,%s::uuid,%s,%s,%s::jsonb)',
                    (uid,sid,doc_id,sha,result['index_status'],json.dumps(result['chunks'],ensure_ascii=True)))
                return cur.fetchone()[0]
    except Exception as e:
        if getattr(e,'sqlstate',None)=='42501':raise HTTPException(403,'Document access denied') from None
        raise HTTPException(503,'Could not save document index; retry shortly') from None

@router.post('/documents/{document_id}/index')
def index_document(document_id:UUID,identity=Depends(verified_identity)):
    token,uid,_=identity
    sid=verified_session_id(token,uid)
    doc_id=str(document_id)
    info=validate_metadata(rpc('jc_get_document',token,{'p_document_id':doc_id}),uid)
    if info.get('deletion_pending'):raise HTTPException(409,'Deletion is pending')
    if not info.get('uploaded'):raise HTTPException(404,'Document is not uploaded')
    # Avoid repeated expensive work if this immutable document is already indexed.
    records=rpc('jc_list_documents',token,{'p_case_id':info['case_id']})
    current=next((d for d in records if d['id']==doc_id),None)
    if current and current.get('index_status') in ('ready','partial'):
        return clean_response({'index_status':current['index_status'],'chunk_count':current.get('chunk_count',0)})
    if not SLOT.acquire(blocking=False):raise HTTPException(429,'Indexing capacity is busy; retry shortly')
    try:
        data=storage_request(token,info['storage_path'])
        if len(data)!=info.get('size_bytes') or hashlib.sha256(data).hexdigest()!=info.get('sha256'):
            raise HTTPException(409,'Document integrity verification failed')
        result=extract_bounded(data,info['media_type'])
        return clean_response(save_index(uid,sid,doc_id,info['sha256'],result))
    finally:SLOT.release()

@router.post('/cases/{case_id}/search')
def search(case_id:UUID,payload:SearchInput,identity=Depends(verified_identity)):
    if not payload.overview and not payload.question:raise HTTPException(422,'Enter a search question')
    # Lazy import avoids the existing chat -> retrieval dependency cycle.
    from backend.cloud_chat import db
    from backend.cloud_quality import owned_case_records,select_sources,coverage
    with db(identity) as c:
        rows=owned_case_records(c,identity[1],case_id)
        inventory=coverage(c,identity[1],case_id)
    return clean_response({'sources':select_sources(rows,payload.question,payload.overview),
        'documents_total':len(inventory),
        'documents_indexed':sum(d['index_status'] in ('ready','partial') for d in inventory),
        'documents_partial':sum(d['index_status']=='partial' for d in inventory)})
