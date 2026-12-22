"""One-time JurisChron owner migration. Run locally, not on Render.
Default: dry-run. --apply requires local confirmation and credentials in memory.
No deletion, no overwrite, no authentication database or shared training import.
"""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import ssl
import sys
from contextlib import closing
from datetime import datetime, timezone
from getpass import getpass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPRedirectHandler
from uuid import UUID, uuid5

from owner_migration_preview import inspect, db, table_names, canonical_id

PROJECT = 'loxpzgmgbuigwgkmpatx'
HOST = 'aws-1-eu-west-1.pooler.supabase.com'
BUCKET = 'jc-private-documents'
BASE = 'https://' + PROJECT + '.supabase.co'
NS = UUID('5c289774-086d-476c-8f3b-1a45160e7b1a')
MAX_FILE = 10 * 1024**2
MAX_STORAGE = 400 * 1024**2  # conservative migration headroom
MAX_DB = 300 * 1024**2
MEDIA = {'.pdf':'application/pdf','.docx':'application/vnd.openxmlformats-officedocument.wordprocessingml.document','.txt':'text/plain'}

class Stop(Exception):
    pass

def require(value, message):
    if not value:
        raise Stop(message)

def uid(value):
    v = canonical_id(value)
    require(v, 'Unexpected invalid local ID; no records changed.')
    return v

def stable(*parts):
    return str(uuid5(NS, json.dumps(parts, ensure_ascii=True, separators=(',',':'))))

def timestamp(value):
    try:
        t = datetime.fromisoformat(str(value).replace('Z','+00:00'))
        if t.tzinfo is None:
            # Earlier versions stored local timestamps without UTC offsets.
            t = t.replace(tzinfo=datetime.now().astimezone().tzinfo)
        return t.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        raise Stop('Invalid stored date: inspect the source database first.') from None

def plain(value, limit=None):
    require(isinstance(value,str) and '\x00' not in value, 'Unexpected non-text or NUL-containing record.')
    require(limit is None or len(value)<=limit, 'A saved text field exceeds its cloud limit.')
    return value

def title_for(case):
    ident=json.loads(case['identity_json'])
    nums=ident.get('case_number',{})
    if isinstance(nums,dict):
        names=[str(k).strip() for k in nums if str(k).strip()]
    elif isinstance(nums,list):
        names=[str(k).strip() for k in nums if str(k).strip()]
    elif isinstance(nums,str):
        names=[nums.strip()] if nums.strip() else []
    else:
        names=[]
    base=' / '.join(names) if names else 'Unnumbered case'
    return (base[:187]+' - '+case['case_id'][:8]).strip()

def source_chunks(records, pdf):
    """Keep every saved nonempty line, packing adjacent records at same page."""
    chunks=[]
    buffer=''
    page=None
    def emit():
        nonlocal buffer
        if buffer:
            chunks.append({'page_no':page,'content':buffer})
            buffer=''
    for r in records:
        p=r.get('page_number') if pdf else None
        if p is not None:
            require(isinstance(p,int) and p>=1,'Invalid saved PDF page number.')
        lines=r.get('lines')
        require(isinstance(lines,list),'Invalid saved line records.')
        raw='\n'.join(plain(x['text']) for x in lines if x['text'].strip())
        if not raw:
            continue
        if not pdf:
            if r.get('paragraph_number') is not None:
                raw='Paragraph '+str(r['paragraph_number'])+'\n'+raw
            elif r.get('table_number') is not None:
                raw='Table '+str(r['table_number'])+' row '+str(r.get('row_number',''))+'\n'+raw
        if p!=page:
            emit()
            page=p
        # Split without losing characters, then pack to same bound as cloud retrieval.
        for start in range(0,len(raw),1500):
            part=raw[start:start+1500]
            separator='\n\n' if buffer and start==0 else ''
            if len(buffer)+len(separator)+len(part)>1500:
                emit()
                separator=''
            buffer+=separator+part
    emit()
    return chunks

def history_sources(value, case_id, docmap):
    if value is None:return []
    require(isinstance(value,list),'Unexpected historical citation array.')
    out=[]
    for i,s in enumerate(value):
        require(isinstance(s,dict),'Unexpected historical citation format.')
        data=s.get('content',s.get('text',s.get('excerpt',s.get('source_text',''))))
        if not isinstance(data,str):data=''
        data=plain(data)
        source_id=str(s.get('document_id') or s.get('source_document_id') or '')
        mapped=docmap.get((case_id,source_id))
        name=s.get('filename') or s.get('title') or s.get('source_document') or 'Historical reference'
        if not isinstance(name,str):name='Historical reference'
        page=s.get('page_no') or s.get('page_number') or s.get('pdf_page') or s.get('page')
        try:page=int(page); page=page if page>0 else None
        except (ValueError,TypeError):page=None
        reference=s.get('source_reference') or s.get('location')
        if isinstance(reference,dict):reference=json.dumps(reference,ensure_ascii=False)
        if not isinstance(reference,str):reference=''
        cite=s.get('citation_id') or s.get('label') or ('S'+str(i+1))
        if not isinstance(cite,str):cite='S'+str(i+1)
        item={'document_id':mapped,'filename':plain(name)[:255],'content':data,
              'page_no':page,'chunk_no':i,'citation_id':plain(cite)[:64],
              'source_reference':plain(reference)[:1000]}
        url=s.get('source_url')
        # Keep source URL as archival metadata, never a local or non-HTTPS URL.
        if isinstance(url,str) and url.startswith('https://') and len(url)<=2048:
            item['source_url']=url
        out.append(item)
    return out

def build_plan(root, local, expected_owner=None):
    info=inspect(root,local)
    require(expected_owner is None or info['owner_email']==expected_owner.strip().lower(),'The configured desktop owner does not match the explicitly selected migration account.')
    blockers=set(info['checks'])-{'documents_needing_larger_index','documents_without_saved_text'}
    require(not blockers,'Preview reported missing or incompatible records. Resolve them before importing.')
    require(info['case_records_not_in_catalog']==0,'Uncatalogued case data needs separate review.')
    require(info['chat_history']['sessions_with_missing_case']==0 and info['chat_history']['turns_without_session']==0 and info['chat_history']['unreadable_responses']==0,'Invalid or orphaned chat records require review.')
    cases=[]; docs=[]; sessions=[]; turns=[]; docmap={}
    page_dir=root/'backend'/'vector_store'/'page_records'
    with closing(db(root/'database'/'jurischron.db')) as c:
        c.execute('BEGIN')
        catalog={r['case_id']:dict(r) for r in c.execute('SELECT case_id,identity_json,first_imported_at,last_synced_at FROM cases')}
        require(len(catalog)==info['case_catalog']['cases'],'Case catalog changed during preview. Stop the local application and retry.')
        all_docs=list(c.execute('SELECT case_id,document_id,filename FROM documents ORDER BY case_id,document_key'))
        for cid,row in sorted(catalog.items()):
            cid=uid(cid)
            cases.append({'id':cid,'title':plain(title_for(row),200),'created_at':timestamp(row['first_imported_at'])})
            records=json.loads((page_dir/(cid+'.json')).read_text(encoding='utf-8-sig'))
            grouped={}
            for r in records:
                grouped.setdefault(uid(r['source_document_id']),[]).append(r)
            expected={uid(r['document_id']):r['filename'] for r in all_docs if r['case_id']==cid}
            require(set(grouped)<=set(expected),'Page records include a document absent from the case catalog.')
            for did,name in expected.items():
                require(isinstance(name,str) and 1<=len(name)<=255 and not any(ord(v)<32 or v in '/\\' for v in name),'Invalid document filename.')
                ext=Path(name).suffix.lower()
                require(ext in MEDIA,'Unsupported saved file extension.')
                file=root/'backend'/'uploads'/(did+ext)
                require(file.resolve().is_relative_to((root/'backend'/'uploads').resolve()),'Invalid upload path.')
                raw=file.read_bytes()
                require(0<len(raw)<=MAX_FILE,'An original file exceeds cloud limits.')
                if ext=='.pdf':require(raw.startswith(b'%PDF-'),'Invalid PDF header.')
                if ext=='.docx':require(raw.startswith(b'PK'),'Invalid DOCX header.')
                if ext=='.txt':raw.decode('utf-8-sig')
                digest=hashlib.sha256(raw).hexdigest()
                mapped=stable('document',cid,did)
                docmap[cid,did]=mapped
                records_for=grouped.get(did,[])
                chunks=source_chunks(records_for, ext=='.pdf')
                blank_pages=any(not any(i.get('text','').strip() for i in v['lines']) for v in records_for) if ext=='.pdf' else False
                docs.append({'id':mapped,'case_id':cid,'filename':name,'media_type':MEDIA[ext],
                             'data':raw,'sha256':digest,'size_bytes':len(raw),'chunks':chunks,
                             'index_status':('partial' if blank_pages else 'ready') if chunks else 'no_text',
                             'created_at':timestamp(row['first_imported_at'])})
    caseids={x['id'] for x in cases}
    with closing(db(local/'chat_sessions.db')) as c:
        c.execute('BEGIN')
        names=table_names(c)
        titles={r[0]:r[1] for r in c.execute('SELECT session_id,title FROM chat_session_titles')} if 'chat_session_titles' in names else {}
        feedback={r['turn_id']:dict(r) for r in c.execute('SELECT turn_id,rating,comment,updated_at FROM jurischron_feedback')} if 'jurischron_feedback' in names else {}
        for row in c.execute('SELECT id,case_id,created_at FROM chat_sessions ORDER BY created_at,id'):
            sid=uid(row['id'])
            cid=uid(row['case_id']) if row['case_id'] else None
            require(cid is None or cid in caseids,'A saved chat points to a missing case.')
            saved=list(c.execute('SELECT id,question,response_json,created_at FROM chat_turns WHERE session_id=? ORDER BY id',(sid,)))
            first=saved[0]['question'] if saved else 'New chat'
            label=' '.join(str(titles.get(sid) or first or 'New chat').split()) or 'New chat'
            created=timestamp(row['created_at'])
            updated=max([created]+[timestamp(t['created_at']) for t in saved])
            sessions.append({'id':sid,'case_id':cid,'title':plain(label[:200]),'created_at':created,'updated_at':updated})
            for seq,t in enumerate(saved,1):
                response=json.loads(t['response_json'])
                require(isinstance(response,dict),'Invalid saved chat response.')
                q=plain(t['question'],32000)
                require(bool(q.strip()),'Blank old chat question.')
                a=plain(response.get('answer') or '')
                status=str(response.get('status') or 'historical')
                # Never enqueue, execute or regenerate any historical response.
                if status in ('queued','pending','running') or status.startswith('running:'):
                    status='historical'
                require(len(status)<=100,'Unexpected saved chat status.')
                turns.append({'id':stable('turn',sid,str(t['id'])),'session_id':sid,'seq':seq,
                              'question':q,'answer':a,'status':status,'sources':history_sources(response.get('sources',[]),cid,docmap),
                              'created_at':timestamp(t['created_at'])})
                if t['id'] in feedback:
                    f=feedback[t['id']]
                    require(f['rating'] in (-1,1),'Unexpected historical feedback rating.')
                    turns[-1]['feedback']={'rating':'up' if f['rating']==1 else 'down','comment':plain(f['comment'],10000),'updated_at':timestamp(f['updated_at'])}
    require(len(cases)==info['cases_including_saved_page_records'],'Cases changed during migration preview.')
    require(len(docs)==info['document_references'],'Documents changed during migration preview.')
    require(len(sessions)==info['chat_history']['sessions'] and len(turns)==info['chat_history']['turns'],'Chat data changed during migration preview.')
    require(len(cases)<=25 and len(sessions)<=100 and all(t['seq']<=100 for t in turns),'Existing UI limits would hide some imported records.')
    require(sum(d['size_bytes'] for d in docs)<=MAX_STORAGE,'Migration exceeds conservative storage headroom.')
    return info,cases,docs,sessions,turns

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

class Storage:
    def __init__(self, key):
        require(re.fullmatch(r'sb_secret_[A-Za-z0-9_-]{10,250}',key) is not None,'Use a Supabase secret key (sb_secret_...), not a Google key or a publishable key.')
        self.key=key
        self.opener=build_opener(NoRedirect())
    def request(self, method, path, data=None, media=None):
        headers={'apikey':self.key,'Authorization':'Bearer '+self.key}
        if data is not None:
            headers.update({'Content-Type':media,'x-upsert':'false'})
        # Server and bucket are fixed. No redirect can receive credentials.
        route='/storage/v1/object/'+('authenticated/' if method=='GET' else '')+BUCKET+'/'+path
        req=Request(BASE+route,data=data,headers=headers,method=method)
        try:
            with self.opener.open(req,timeout=45) as r:
                raw=r.read(MAX_FILE+1 if method=='GET' else 65537)
                require(len(raw)<=(MAX_FILE if method=='GET' else 65536),'Unexpected storage response size.')
                return r.status,raw
        except HTTPError as e:
            raw=e.read(8192)
            if method=='GET' and e.code in (400,404):
                try:
                    obj=json.loads(raw)
                    msg=str(obj.get('message','')).lower()
                    code=str(obj.get('statusCode',''))
                    if e.code==404 or code=='404' or msg in ('object not found','the resource was not found'):
                        return 404,b''
                except (ValueError,AttributeError):
                    if e.code==404:return 404,b''
            raise Stop('Storage request failed (HTTP '+str(e.code)+'). Check the temporary secret key and internet connection.') from None
        except (URLError,TimeoutError,OSError):
            raise Stop('Storage connection interrupted. Run the same command again after reconnecting.') from None
    def ensure(self, owner_id, d):
        path=uid(owner_id)+'/'+uid(d['id'])
        status,raw=self.request('GET',path)
        if status==404:
            self.request('POST',path,d['data'],d['media_type'])
            status,raw=self.request('GET',path)
        require(status==200 and hashlib.sha256(raw).hexdigest()==d['sha256'],'Uploaded file did not match its original SHA-256. No records were overwritten.')
        return path

class DictCursor:
    # pg8000 is DB-API compliant but returns positional rows. Preserve the
    # importer's tested dict-row contract without interpolating SQL values.
    def __init__(self, cursor):
        self.raw=cursor
    def __enter__(self):
        return self
    def __exit__(self, *exc):
        self.raw.close()
    def execute(self, sql, args=()):
        self.raw.execute(sql,args)
        return self
    def as_dict(self,row):
        if row is None:return None
        return dict(zip((col[0] for col in self.raw.description),row))
    def fetchone(self):
        return self.as_dict(self.raw.fetchone())
    def fetchall(self):
        return [self.as_dict(r) for r in self.raw.fetchall()]

class Pg8000Connection:
    def __init__(self, conn):
        self.raw=conn
    def __enter__(self):
        return self
    def __exit__(self, kind, value, trace):
        # The migration explicitly commits only after verification. Never
        # commit on context exit. Close the connection on every path.
        try:
            if kind is not None:
                self.raw.rollback()
        except Exception:
            pass  # Preserve the original exception, even if the socket died.
        finally:
            try:self.raw.close()
            except Exception:
                if kind is None:raise
    def cursor(self):
        return DictCursor(self.raw.cursor())
    def rollback(self):
        self.raw.rollback()
    def commit(self):
        self.raw.commit()

def connect_pg(password, cert):
    # Prefer the pure-Python driver: Windows application-control policies can
    # reject the libpq DLL even after psycopg[binary] installs successfully.
    try:
        import pg8000.dbapi as pg
    except ImportError:
        pg=None
    if pg is not None:
        # Explicit SSLContext is essential: never use the driver's opportunistic
        # SSL defaults, never disable certificate or hostname verification.
        tls=ssl.create_default_context(cafile=None if cert=='system' else cert)
        tls.check_hostname=True
        tls.verify_mode=ssl.CERT_REQUIRED
        tls.minimum_version=ssl.TLSVersion.TLSv1_2
        raw=pg.connect(host=HOST, port=5432, database='postgres',
                       user='postgres.'+PROJECT, password=password,
                       ssl_context=tls, timeout=60, application_name='jc-owner-import')
        raw.autocommit=False
        print('PASS: secure PostgreSQL connection (pg8000, verified TLS).',flush=True)
        return Pg8000Connection(raw)
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError:
        raise Stop('The PostgreSQL driver could not load (Windows DLL/import error or missing package). Install pg8000==1.31.8 in .venv312 and retry.') from None
    raw=psycopg.connect(host=HOST, port=5432, dbname='postgres', user='postgres.'+PROJECT,
                       password=password, sslmode='verify-full',sslrootcert=cert,
                       row_factory=dict_row, connect_timeout=12, application_name='jc-owner-import')
    print('PASS: secure PostgreSQL connection (psycopg, verified TLS).',flush=True)
    return raw

def owner_and_guard(c, expected_owner):
    c.execute("""SELECT u.id::text AS id FROM auth.users u JOIN jc_cloud.profiles p ON p.user_id=u.id
                 WHERE lower(u.email)=%s AND u.email_confirmed_at IS NOT NULL""",(expected_owner,))
    found=c.fetchall()
    require(len(found)==1,'The exact verified cloud owner profile could not be found. Sign in to JurisChron first.')
    user=found[0]['id']
    c.execute('SELECT public,file_size_limit FROM storage.buckets WHERE id=%s',(BUCKET,))
    bucket=c.fetchone()
    require(bucket and bucket['public'] is False and int(bucket['file_size_limit'] or 0)>=MAX_FILE,'Cloud bucket is not the expected private bucket.')
    c.execute("""SELECT count(*) AS n FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='jc_cloud' AND c.relkind='r' AND c.relrowsecurity AND c.relforcerowsecurity
        AND c.relname IN ('profiles','workspace_admins','cases','documents','document_chunks','sessions','turns','feedback','knowledge_sources','knowledge_chunks')""")
    require(c.fetchone()['n']==10,'Cloud RLS protection differs from the expected schema.')
    for role in ('anon','authenticated','service_role'):
        c.execute("SELECT has_schema_privilege(%s::name,'jc_cloud','USAGE') AS allowed",(role,))
        require(not c.fetchone()['allowed'],'Private workspace schema grants are not safe.')
    return user

def existing_maps(c, user):
    out={}
    for table in ('cases','documents','sessions','turns'):
        c.execute(f'SELECT id::text AS id FROM jc_cloud.{table} WHERE owner_id=%s',(user,))
        out[table]={r['id'] for r in c.fetchall()}
    return out

def preflight(c, user, plan, existing):
    _,cases,docs,sessions,turns=plan
    require(len(existing['cases']|{x['id'] for x in cases})<=25,'Cloud case quota would be exceeded.')
    require(len(existing['sessions']|{x['id'] for x in sessions})<=100,'Cloud conversation quota would be exceeded.')
    # Owner administrative import can restore up to original visible workspace size.
    # Existing member upload quotas are unchanged; never consume the project limit.
    nnew=sum(d['id'] not in existing['documents'] for d in docs)
    c.execute('SELECT count(*) AS n FROM jc_cloud.documents')
    require(c.fetchone()['n']+nnew<=50,'Cloud project document limit would be exceeded.')
    c.execute('SELECT pg_database_size(current_database()) AS n')
    require(c.fetchone()['n']<MAX_DB,'Database has insufficient free-plan migration headroom.')
    c.execute("""SELECT coalesce(sum((metadata->>'size')::bigint),0) AS n FROM storage.objects
                   WHERE metadata->>'size' ~ '^[0-9]+$'""")
    require(int(c.fetchone()['n'])+sum(x['size_bytes'] for x in docs)<MAX_STORAGE,'Cloud file storage lacks migration headroom.')
    # Refuse mismatched existing IDs, including turns with an existing sequence.
    for row in cases:
        if row['id'] in existing['cases']:
            c.execute('SELECT title FROM jc_cloud.cases WHERE owner_id=%s AND id=%s',(user,row['id']))
            require(c.fetchone()['title']==row['title'],'A cloud case already uses a different title for a legacy case ID.')
    for d in docs:
        if d['id'] in existing['documents']:
            c.execute('SELECT case_id::text AS case_id,filename,sha256,size_bytes,storage_path FROM jc_cloud.documents WHERE owner_id=%s AND id=%s',(user,d['id']))
            r=c.fetchone()
            require(r['case_id']==d['case_id'] and r['filename']==d['filename'] and r['sha256']==d['sha256'] and r['size_bytes']==d['size_bytes'] and r['storage_path']==user+'/'+d['id'],'Existing document ID has different metadata.')
    for s in sessions:
        if s['id'] in existing['sessions']:
            c.execute('SELECT case_id::text AS case_id FROM jc_cloud.sessions WHERE owner_id=%s AND id=%s',(user,s['id']))
            require(c.fetchone()['case_id']==s['case_id'],'Existing chat ID belongs to another case.')
    for t in turns:
        c.execute('SELECT id::text AS id,question,answer FROM jc_cloud.turns WHERE owner_id=%s AND session_id=%s AND seq=%s',(user,t['session_id'],t['seq']))
        x=c.fetchone()
        require(x is None or (x['id']==t['id'] and x['question']==t['question'] and x['answer']==t['answer']),'A conversation sequence already holds a different answer.')

def write_records(c, user, plan, existing, storage_paths):
    _,cases,docs,sessions,turns=plan
    for row in cases:
        c.execute('INSERT INTO jc_cloud.cases(owner_id,id,title,created_at) VALUES(%s,%s,%s,%s) ON CONFLICT(owner_id,id) DO NOTHING',(user,row['id'],row['title'],row['created_at']))
    for d in docs:
        if d['id'] in existing['documents']:
            continue
        c.execute("""INSERT INTO jc_cloud.documents(owner_id,id,case_id,filename,size_bytes,media_type,storage_path,sha256,created_at,index_status,indexed_at)
                     VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,now())""",
                  (user,d['id'],d['case_id'],d['filename'],d['size_bytes'],d['media_type'],storage_paths[d['id']],d['sha256'],d['created_at'],d['index_status']))
        for i,x in enumerate(d['chunks']):
            c.execute('INSERT INTO jc_cloud.document_chunks(owner_id,document_id,chunk_no,page_no,content) VALUES(%s,%s,%s,%s,%s)',(user,d['id'],i,x['page_no'],x['content']))
    for s in sessions:
        c.execute('INSERT INTO jc_cloud.sessions(owner_id,id,case_id,title,created_at,updated_at) VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(owner_id,id) DO NOTHING',
                  (user,s['id'],s['case_id'],s['title'],s['created_at'],s['updated_at']))
    for t in turns:
        c.execute('INSERT INTO jc_cloud.turns(owner_id,id,session_id,seq,question,answer,status,sources,created_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s) ON CONFLICT(owner_id,id) DO NOTHING',
                  (user,t['id'],t['session_id'],t['seq'],t['question'],t['answer'],t['status'],json.dumps(t['sources'],ensure_ascii=True),t['created_at']))
        if t.get('feedback'):
            f=t['feedback']
            c.execute('INSERT INTO jc_cloud.feedback(owner_id,turn_id,rating,reason,comment,updated_at) VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(owner_id,turn_id) DO NOTHING',
                      (user,t['id'],f['rating'],'Imported historical feedback',f['comment'],f['updated_at']))
    # Explicit administrative owner binding; this is not a grant over other members' cases.
    c.execute('INSERT INTO jc_cloud.workspace_admins(user_id) VALUES(%s) ON CONFLICT(user_id) DO NOTHING',(user,))
    # Check every imported ID exists and all files have private bucket metadata, before commit.
    after=existing_maps(c,user)
    for name, rows in zip(('cases','documents','sessions','turns'),(cases,docs,sessions,turns)):
        require({x['id'] for x in rows}<=after[name],'Imported record count check failed.')
    for d in docs:
        c.execute('SELECT count(*) AS n FROM storage.objects WHERE bucket_id=%s AND name=%s',(BUCKET,storage_paths[d['id']]))
        require(c.fetchone()['n']==1,'Private storage registration missing.')
        c.execute('SELECT count(*) AS n FROM jc_cloud.document_chunks WHERE owner_id=%s AND document_id=%s',(user,d['id']))
        require(c.fetchone()['n']==len(d['chunks']),'Saved evidence chunk count differs. The migration has stopped without overwriting.')
    return {k:len(v) for k,v in after.items()}

def migrate(plan,password,secret,cert):
    client=Storage(secret)
    # Use two transactions: verify destination before sending data, upload immutable objects,
    # then reverify and commit relational records atomically. Interrupted uploads are private
    # and retryable by deterministic ID; no automatic deletion or overwrite.
    with connect_pg(password,cert) as conn:
        with conn.cursor() as c:
            user=owner_and_guard(c,plan[0]['owner_email'])
            current=existing_maps(c,user)
            preflight(c,user,plan,current)
        conn.rollback()
        print('PASS: verified owner, private storage and database limits.',flush=True)
        paths={}
        for i,d in enumerate(plan[2],1):
            paths[d['id']]=client.ensure(user,d)
            print('Verified private file '+str(i)+'/'+str(len(plan[2])),flush=True)
        with conn.cursor() as c:
            c.execute("SET LOCAL lock_timeout='10s'")
            # Serialize with normal case/session and document creation and concurrent importer.
            c.execute('SELECT pg_advisory_xact_lock(536198242)')
            c.execute('SELECT pg_advisory_xact_lock(536198243)')
            require(owner_and_guard(c,plan[0]['owner_email'])==user,'Owner identity changed during import.')
            current=existing_maps(c,user)
            preflight(c,user,plan,current)
            after=write_records(c,user,plan,current,paths)
        conn.commit()
    return after

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,default=Path.cwd())
    p.add_argument('--local-data',type=Path,default=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'JurisChron_AI')
    p.add_argument('--apply',action='store_true')
    p.add_argument('--owner-email',help='Explicit cloud owner email; must match original desktop owner')
    p.add_argument('--ca-file',type=Path)
    a=p.parse_args()
    try:
        require(not a.apply or a.owner_email,'--apply requires --owner-email matching the original desktop owner.')
        plan=build_plan(a.root.resolve(),a.local_data.resolve(),a.owner_email)
        info,cases,docs,sessions,turns=plan
        print('OWNER:',info['owner_email'])
        print('READY TO MIGRATE:',len(cases),'cases,',len(docs),'documents,',len(sessions),'conversations,',len(turns),'turns.')
        print('Saved evidence chunks:',sum(len(x['chunks']) for x in docs))
        print('Unlinked upload files left on laptop:',info['unlinked_upload_files'])
        print('Learning Studio, law/judgment indexes and exact saved timelines are not included in this import.')
        if not a.apply:
            print('DRY RUN SUCCESS. No network connection or data changes.')
            return
        print('Destination: your private Supabase project '+PROJECT+'. No original data is removed.')
        print('Close the desktop JurisChron backend before continuing. Use only data you are authorized to store in this cloud project.')
        print('The online application still needs a full end-to-end security review for confidential legal data.')
        if input('Type IMPORT to copy the listed private records: ').strip()!='IMPORT':
            print('Cancelled. No records uploaded.');return
        cert=str(a.ca_file.resolve()) if a.ca_file else 'system'
        if a.ca_file:require(a.ca_file.is_file(),'Supabase root certificate file was not found.')
        password=getpass('Supabase DATABASE password (hidden): ')
        require(bool(password),'Database password is required.')
        secret=getpass('Temporary Supabase SECRET key (sb_secret_..., hidden): ')
        result=migrate(plan,password,secret,cert)
        print('IMPORT COMPLETED. Verified totals for your cloud owner:',json.dumps(result))
        print('Your original data and original login were not changed. Revoke the temporary import secret key now.')
    except Stop as exc:
        print('IMPORT STOPPED:',exc)
        print('No local records changed. If uploads started, retry the same import; verified private objects are reused.')
        sys.exit(1)
    except Exception as exc:
        # Do not print credential-bearing connection errors, SQL values, or record text.
        print('IMPORT STOPPED:',type(exc).__name__)
        # PostgreSQL SQLSTATE is five characters, never print raw error messages.
        sqlstate=getattr(exc,'sqlstate',None)
        if not sqlstate and exc.args and isinstance(exc.args[0],dict):
            sqlstate=exc.args[0].get('C')
        if isinstance(sqlstate,str) and re.fullmatch(r'[0-9A-Z]{5}',sqlstate):
            print('PostgreSQL SQLSTATE:',sqlstate)
        print('No local records changed. Check the certificate, connection, and original schema. Database writes are transactional.')
        sys.exit(1)

if __name__=='__main__':main()
