"""Compatibility endpoints for original workspace pages. All queries scope to the
verified account and active session; no ownership, grant or schema changes."""
import re
import io
from uuid import UUID
from datetime import datetime
from fastapi import APIRouter,Depends,HTTPException
from fastapi.responses import Response
from pydantic import BaseModel,ConfigDict,Field
from backend.cloud_auth import verified_identity,clean_response
from backend.cloud_chat import db,session,serialize,worker_online
router=APIRouter(prefix='/api/member')

class Rename(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    title:str=Field(min_length=1,max_length=200)

def require_case(c,uid,case_id):
    c.execute('SELECT title FROM jc_cloud.cases WHERE owner_id=%s AND id=%s',(uid,case_id))
    row=c.fetchone()
    if not row:raise HTTPException(404,'Case not found')
    return row

@router.get('/workspace/overview')
def overview(identity=Depends(verified_identity)):
    uid=identity[1]
    with db(identity) as c:
        c.execute("""SELECT c.id,c.title,c.created_at,count(d.id)::int AS document_count,
         coalesce(sum((SELECT count(*) FROM jc_cloud.document_chunks p WHERE p.owner_id=d.owner_id AND p.document_id=d.id)),0)::int AS record_count
         FROM jc_cloud.cases c LEFT JOIN jc_cloud.documents d ON d.owner_id=c.owner_id AND d.case_id=c.id
         WHERE c.owner_id=%s GROUP BY c.id,c.title,c.created_at ORDER BY c.created_at DESC""",(uid,))
        cases=[serialize(r) for r in c.fetchall()]
        c.execute('SELECT count(*) AS n FROM jc_cloud.sessions WHERE owner_id=%s',(uid,))
        count=c.fetchone()['n']
    return clean_response({'cases':cases,'total_chats':count,'document_count':sum(x['document_count'] for x in cases),'worker_online':worker_online()})

def records(c,uid,case_id):
    require_case(c,uid,case_id)
    c.execute("""SELECT d.id AS document_id,d.filename,p.chunk_no,p.page_no,p.content
        FROM jc_cloud.documents d JOIN jc_cloud.document_chunks p
        ON p.owner_id=d.owner_id AND p.document_id=d.id
        WHERE d.owner_id=%s AND d.case_id=%s AND d.index_status IN ('ready','partial')
        ORDER BY d.created_at,d.id,p.chunk_no LIMIT 1600""",(uid,case_id))
    return [serialize(r) for r in c.fetchall()]

@router.get('/workspace/cases/{case_id}/records')
def list_records(case_id:UUID,identity=Depends(verified_identity)):
    with db(identity) as c:rows=records(c,identity[1],case_id)
    return clean_response({'records':[{k:v for k,v in r.items() if k!='content'}|{'total_lines':len(r['content'].splitlines()),'record_index':i+1} for i,r in enumerate(rows)]})

@router.get('/workspace/cases/{case_id}/records/{record_index}')
def read_record(case_id:UUID,record_index:int,identity=Depends(verified_identity)):
    if not 1<=record_index<=1600:raise HTTPException(404,'Record not found')
    with db(identity) as c:rows=records(c,identity[1],case_id)
    if record_index>len(rows):raise HTTPException(404,'Record not found')
    return clean_response(rows[record_index-1])

DATE=re.compile(r'\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{4}|\d{1,2}\s+(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{4})\b',re.I)
def date_value(value):
    for fmt in ('%Y-%m-%d','%d/%m/%Y','%d-%m-%Y','%d %B %Y'):
        try:return datetime.strptime(value,fmt).date().isoformat()
        except ValueError:pass
    return None
def timeline_rows(rows):
    events=[];seen=set()
    for r in rows:
        for line in r['content'].splitlines():
            for m in DATE.finditer(line):
                date=date_value(m.group())
                key=(date,r['document_id'],line)
                if not date or key in seen:continue
                seen.add(key)
                events.append({'date':date,'event':line[:350],'source_document':r['filename'],
                   'source_reference':f"PDF page {r['page_no']}, passage {r['chunk_no']+1}" if r['page_no'] else f"Passage {r['chunk_no']+1}",'source_text':line})
                if len(events)>=500:return sorted(events,key=lambda x:x['date'])
    return sorted(events,key=lambda x:x['date'])

@router.get('/workspace/cases/{case_id}/timeline')
def timeline(case_id:UUID,identity=Depends(verified_identity)):
    with db(identity) as c:rows=records(c,identity[1],case_id)
    return clean_response({'timeline':timeline_rows(rows),'limitation':'Dated text only; dates do not establish findings or proceedings.'})

@router.get('/workspace/analytics')
def analytics(identity=Depends(verified_identity)):
    uid=identity[1]
    with db(identity) as c:
        c.execute("""SELECT CASE WHEN status LIKE 'running:%%' THEN 'running' ELSE status END AS status,
            count(*) AS n FROM jc_cloud.turns WHERE owner_id=%s GROUP BY 1""",(uid,))
        statuses={r['status']:r['n'] for r in c.fetchall()}
        c.execute('SELECT rating,count(*) AS n FROM jc_cloud.feedback WHERE owner_id=%s GROUP BY rating',(uid,))
        ratings={r['rating']:r['n'] for r in c.fetchall()}
    return clean_response({'saved_chat_statuses':statuses,'feedback_counts':ratings,'http_metrics':[],
       'saved_verification_statuses':{},'limitation':'Private saved activity only. No independent factual verification, HTTP timing or duration model is available.'})

@router.patch('/chat/sessions/{sid}')
def rename(sid:UUID,payload:Rename,identity=Depends(verified_identity)):
    uid=identity[1]
    with db(identity) as c:
        session(c,uid,sid,True)
        c.execute('UPDATE jc_cloud.sessions SET title=%s,updated_at=now() WHERE owner_id=%s AND id=%s RETURNING id,case_id,title,updated_at',(payload.title,uid,sid))
        row=serialize(c.fetchone())
    return clean_response(row)

# Generate an authenticated, bounded report on demand; no public file link,
# no local disk, no external model required.
def report_bytes(title,rows):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.lib.utils import simpleSplit
    out=io.BytesIO();canvas=Canvas(out,pagesize=A4,pageCompression=1)
    w,h=A4;y=h-48
    def line(text,bold=False):
        nonlocal y
        font='Helvetica-Bold' if bold else 'Helvetica'
        # Helvetica cannot reliably render all scripts; refuse rather than corrupt them.
        try:text.encode('cp1252')
        except UnicodeEncodeError:raise HTTPException(422,'PDF report supports Latin-script text only; download the original documents for other scripts.') from None
        for part in simpleSplit(text,font,10,w-88) or ['']:
            if y<48:canvas.showPage();y=h-48
            canvas.setFont(font,10);canvas.drawString(44,y,part);y-=14
    line('JurisChron AI — Extracted case record report',True);line(title,True)
    line('Sample records only. Extracts are not a judgment or verified legal conclusion.')
    line('Up to 20 indexed passages; review original documents for complete context.')
    for i,r in enumerate(rows[:20],1):
        line('');line(f"[S{i}] {r['filename']} — "+(f"Page {r['page_no']}, " if r['page_no'] else '')+f"passage {r['chunk_no']+1}",True)
        for paragraph in r['content'].splitlines():line(paragraph)
    canvas.save();return out.getvalue()

@router.get('/workspace/cases/{case_id}/report')
def report(case_id:UUID,identity=Depends(verified_identity)):
    with db(identity) as c:
        title=require_case(c,identity[1],case_id)['title']
        rows=records(c,identity[1],case_id)
    if not rows:raise HTTPException(422,'Index at least one document before creating a report.')
    return Response(report_bytes(title,rows),media_type='application/octet-stream',headers={'Cache-Control':'no-store','Content-Disposition':'attachment; filename="jurischron-case-report.pdf"','X-Content-Type-Options':'nosniff'})
