"""Owner-only document name changes and retriable, storage-first deletion."""
import json
from urllib.request import Request,build_opener
from urllib.error import HTTPError,URLError
from uuid import UUID

from fastapi import APIRouter,Depends,HTTPException
from pydantic import BaseModel,ConfigDict,Field
from backend.cloud_auth import verified_identity,clean_response,config,PROJECT_URL,NoRedirect
from backend.cloud_chat import db
from backend.cloud_workspace import MEDIA

router=APIRouter(prefix='/api/member')

class RenameDocument(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    filename:str=Field(min_length=1,max_length=255)

def checked_filename(name,old_name,media_type):
    stem,dot,extension=name.rpartition('.')
    if (not stem.strip() or not dot or len(name)>255 or
        any(ord(c)<32 or ord(c)==127 or c in '/\\' for c in name)):
        raise HTTPException(422,'Enter a valid document name')
    if MEDIA.get('.'+extension.lower())!=media_type or old_name.rpartition('.')[2].lower()!=extension.lower():
        raise HTTPException(422,'Keep the original file extension')
    return name

def owned_document(c,uid,document_id):
    c.execute("""SELECT id,filename,media_type,storage_path,deletion_pending
        FROM jc_cloud.documents WHERE owner_id=%s AND id=%s FOR UPDATE""",(uid,document_id))
    row=c.fetchone()
    if not row:raise HTTPException(404,'Document not found')
    return row

def checked_path(path,uid,document_id):
    if path!=uid+'/'+str(document_id):
        raise HTTPException(409,'Document storage reference could not be verified')
    return path

def object_exists(c,path):
    c.execute("""SELECT EXISTS(SELECT 1 FROM storage.objects
        WHERE bucket_id='jc-private-documents' AND name=%s) AS present""",(path,))
    return c.fetchone()['present']

def remove_object(token,path):
    # Use Storage API (never DELETE FROM storage.objects). The authenticated
    # JWT can delete only this owner's previously marked document.
    key=config()
    if not key:raise HTTPException(503,'Private storage unavailable; retry deletion')
    request=Request(PROJECT_URL+'/storage/v1/object/jc-private-documents',
        data=json.dumps({'prefixes':[path]}).encode('utf-8'),
        headers={'apikey':key,'Authorization':'Bearer '+token,'Content-Type':'application/json'},
        method='DELETE')
    try:
        with build_opener(NoRedirect()).open(request,timeout=25) as response:
            if len(response.read(65537))>65536:raise ValueError()
    except HTTPError as exc:
        if exc.code==404:return # Metadata absence is independently confirmed below.
        raise HTTPException(503,'Deletion is pending. Try Delete again.') from None
    except (URLError,OSError,TimeoutError,ValueError):
        raise HTTPException(503,'Deletion is pending. Try Delete again.') from None

@router.patch('/documents/{document_id}')
def rename_document(document_id:UUID,payload:RenameDocument,identity=Depends(verified_identity)):
    uid=identity[1]
    with db(identity) as c:
        doc=owned_document(c,uid,document_id)
        if doc['deletion_pending']:raise HTTPException(409,'Deletion is pending')
        filename=checked_filename(payload.filename,doc['filename'],doc['media_type'])
        c.execute('UPDATE jc_cloud.documents SET filename=%s WHERE owner_id=%s AND id=%s',(filename,uid,document_id))
    return clean_response({'id':str(document_id),'filename':filename})

@router.delete('/documents/{document_id}')
def delete_document(document_id:UUID,identity=Depends(verified_identity)):
    token,uid,_=identity
    # Commit the mark first so Storage RLS can see it. Refuse all new index
    # writes or uploads to this path while a failed deletion is being retried.
    with db(identity) as c:
        doc=owned_document(c,uid,document_id)
        path=checked_path(doc['storage_path'],uid,document_id)
        c.execute("""UPDATE jc_cloud.documents SET deletion_pending=true,index_status='failed'
            WHERE owner_id=%s AND id=%s""",(uid,document_id))
        uploaded=object_exists(c,path)
    if uploaded:remove_object(token,path)
    # Revalidate identity and ownership, and confirm the object is removed
    # before cascading only this document's indexed passages.
    with db(identity) as c:
        c.execute("""SELECT storage_path,deletion_pending FROM jc_cloud.documents
            WHERE owner_id=%s AND id=%s FOR UPDATE""",(uid,document_id))
        doc=c.fetchone()
        if doc:
            if not doc['deletion_pending'] or doc['storage_path']!=path or object_exists(c,path):
                raise HTTPException(503,'Deletion is pending. Try Delete again.')
            c.execute('DELETE FROM jc_cloud.documents WHERE owner_id=%s AND id=%s AND deletion_pending',(uid,document_id))
    return clean_response({'id':str(document_id),'deleted':True})
