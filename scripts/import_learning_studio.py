"""Copy original Learning Studio text and metadata into PRIVATE cloud drafts.
Default is read-only local preview. No API secret, Ollama, or file upload needed.
No changes to the old database, owner workspace, other accounts, or deployment.
"""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from getpass import getpass
from pathlib import Path
from urllib.parse import urlsplit

from owner_migration_preview import db, table_names
from import_owner_workspace import (PROJECT, MAX_DB, Stop, require, uid, stable,
                                    plain, timestamp, connect_pg, owner_and_guard)

MAX_ITEMS = 500
MAX_CHUNKS = 20000
MAX_TEXT = 16 * 1024**2
STATES = {'draft', 'private', 'published'}

def json_text(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))

def text_value(value, limit):
    return plain(value, limit)

def read_plan(local, email):
    config = json.loads((local/'google_auth'/'config.json').read_text(encoding='utf-8-sig'))
    owner = config.get('owner_email','')
    require(isinstance(owner,str) and owner.strip().lower()==email,'The local owner email does not match.')
    data = local/'learning_studio.db'
    require(data.is_file(),'Original Learning Studio database not found.')
    require(data.stat().st_size <= 64*1024**2,'Learning Studio database exceeds this importer limit.')
    items, by_id = [], {}
    with closing(db(data)) as c:
        c.execute('BEGIN')
        names = table_names(c)
        require({'ls_documents','ls_lessons','ls_passages'}.issubset(names),'Unexpected Learning Studio schema.')
        n = sum(c.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('ls_documents','ls_lessons'))
        require(n<=MAX_ITEMS,'Too many learning entries for this import.')
        require(c.execute('SELECT count(*) FROM ls_passages').fetchone()[0]<=MAX_CHUNKS,'Too many saved passages.')
        web = {}
        if 'ls_web_sources' in names:
            for r in c.execute('SELECT document_id,url,fetched_at,official FROM ls_web_sources'):
                ident = uid(r['document_id'])
                url = text_value(r['url'],8192)
                # Preserve the historical URL but never fetch it in this importer.
                require(urlsplit(url).scheme.lower() in {'http','https'},'Unrecognized saved website URL.')
                require(r['official'] in (0,1),'Unexpected website metadata.')
                web[ident] = {'url':url,'fetched_at':timestamp(r['fetched_at']).isoformat(),'official':bool(r['official'])}
        def base(r,kind):
            ident=uid(r['id'])
            require(r['state'] in STATES,'Unexpected learning review state.')
            created=timestamp(r['created_at']).isoformat()
            return {'id':stable('learning-studio-v1',email,kind,ident), 'kind':kind,
                    'created':created, 'chunks':[], 'url':None,
                    'meta':{'legacy_id':ident,'kind':kind,'original_state':r['state'],
                            'created_at':created,'updated_at':timestamp(r['updated_at']).isoformat()}}
        for r in c.execute('SELECT id,filename,sha256,state,warnings,created_at,updated_at FROM ls_documents ORDER BY id'):
            s=base(r,'document')
            ident=s['meta']['legacy_id']
            filename=text_value(r['filename'],500)
            require(bool(filename.strip()),'Empty document name.')
            digest=text_value(r['sha256'],64)
            require(re.fullmatch('[0-9a-fA-F]{64}',digest),'Unexpected document hash.')
            s['title']=filename
            s['meta'].update(filename=filename,sha256=digest,warnings=text_value(r['warnings'],400000))
            if ident in web:
                s['meta']['website']=web.pop(ident)
                s['url']=s['meta']['website']['url']
            by_id[ident]=s
            items.append(s)
        require(not web,'Unlinked website reference: inspect before importing.')
        for r in c.execute('SELECT rowid,document_id,location,text FROM ls_passages ORDER BY rowid'):
            ident=uid(r['document_id'])
            require(ident in by_id,'Unlinked Learning Studio passage.')
            content=text_value(r['text'],32000)
            require(bool(content.strip()),'Empty saved passage.')
            by_id[ident]['chunks'].append((text_value(r['location'],10000),content))
        for r in c.execute('SELECT id,question,question_key,answer,source_note,state,created_at,updated_at FROM ls_lessons ORDER BY id'):
            s=base(r,'lesson')
            q=text_value(r['question'],1000)
            a=text_value(r['answer'],15000)
            require(q.strip() and a.strip(),'Empty teaching entry.')
            s['title']=q[:500]
            s['meta'].update(question=q,question_key=text_value(r['question_key'],4000),
                             answer=a,source_note=text_value(r['source_note'],2000))
            s['chunks']=[('Owner teaching entry', 'Question: '+q+'\nAnswer: '+a)]
            items.append(s)
        c.rollback()
    for s in items:
        require(s['chunks'],'A document has no saved passages; inspect it before migration.')
        s['type']='lesson' if s['kind']=='lesson' else 'public_reference'
        s['meta']['import_version']=1
        s['meta']['digest']=hashlib.sha256(json_text(s).encode()).hexdigest()
    total=len(json_text(items).encode())
    require(total<=MAX_TEXT,'Learning Studio export exceeds the importer payload limit.')
    return items

def summary(items):
    return {'documents':sum(s['kind']=='document' for s in items),
            'lessons':sum(s['kind']=='lesson' for s in items),
            'document_passages':sum(len(s['chunks']) for s in items if s['kind']=='document'),
            'website_references':sum(s['url'] is not None for s in items),
            'original_states':dict(Counter(s['meta']['original_state'] for s in items)),
            'cloud_sources':len(items),'cloud_chunks':sum(len(s['chunks']) for s in items)}

def guard(c,email):
    user=owner_and_guard(c,email)
    c.execute('SELECT 1 AS ok FROM jc_cloud.workspace_admins WHERE user_id=%s',(user,))
    require(c.fetchone(),'Imported owner role is not configured.')
    c.execute("SELECT count(*) AS n FROM information_schema.columns WHERE table_schema='jc_cloud' AND table_name='knowledge_sources' AND column_name='studio_metadata' AND data_type='jsonb'")
    require(c.fetchone()['n']==1,'Learning Studio cloud schema is not ready.')
    for role in ('anon','authenticated','service_role'):
        for table in ('knowledge_sources','knowledge_chunks'):
            c.execute("SELECT has_table_privilege(%s::name,%s,'SELECT,INSERT,UPDATE,DELETE') AS allowed",(role,'jc_cloud.'+table))
            require(not c.fetchone()['allowed'],'Unexpected external knowledge-table privileges.')
    c.execute("SELECT count(*) AS n FROM pg_policies WHERE schemaname='jc_cloud' AND tablename IN ('knowledge_sources','knowledge_chunks')")
    require(c.fetchone()['n']==0,'Unexpected knowledge table access policies.')
    c.execute('SELECT pg_database_size(current_database()) AS n')
    require(int(c.fetchone()['n'])<MAX_DB,'Database has insufficient migration headroom.')
    return user

def verify_item(c,user,s):
    c.execute("SELECT created_by::text AS owner,title,source_url,source_type,status,studio_metadata::text AS meta FROM jc_cloud.knowledge_sources WHERE id=%s",(s['id'],))
    r=c.fetchone()
    if not r:return False
    require(r['owner']==user and r['title']==s['title'] and r['source_url']==s['url']
            and r['source_type']==s['type'] and json.loads(r['meta'] or '{}')==s['meta'],
            'A cloud learning entry differs from the local entry; no overwrite attempted.')
    c.execute("SELECT chunk_no,locator,content FROM jc_cloud.knowledge_chunks WHERE source_id=%s ORDER BY chunk_no",(s['id'],))
    actual=[(r['chunk_no'],r['locator'],r['content']) for r in c.fetchall()]
    require(actual==[(i,loc,txt) for i,(loc,txt) in enumerate(s['chunks'])],
            'Existing learning passages differ; no overwrite attempted.')
    return True

def write_items(c,user,items):
    reused=0
    for s in items:
        if verify_item(c,user,s):
            reused+=1
            continue
        c.execute("""INSERT INTO jc_cloud.knowledge_sources(id,created_by,title,source_url,source_type,status,created_at,studio_metadata)
            VALUES(%s,%s,%s,%s,%s,'draft',%s::timestamptz,%s::jsonb)""",
            (s['id'],user,s['title'],s['url'],s['type'],s['created'],json_text(s['meta'])))
        # One bounded parameterized batch per source avoids thousands of
        # transcontinental database round trips from the Windows laptop.
        chunks=[{'chunk_no':i,'locator':loc,'content':txt} for i,(loc,txt) in enumerate(s['chunks'])]
        c.execute("""INSERT INTO jc_cloud.knowledge_chunks(source_id,chunk_no,locator,content)
          SELECT %s::uuid,x.chunk_no,x.locator,x.content
          FROM jsonb_to_recordset(%s::jsonb) AS x(chunk_no integer,locator text,content text)""",
          (s['id'],json_text(chunks)))
        require(verify_item(c,user,s),'Verification failed for inserted learning entry.')
    return reused

def migrate(items,email,password,cert):
    with connect_pg(password,cert) as conn:
        with conn.cursor() as c:
            c.execute("SET LOCAL lock_timeout='10s'")
            c.execute("SET LOCAL statement_timeout='60s'")
            c.execute("SELECT pg_advisory_xact_lock(536198249)")
            user=guard(c,email)
            print('PASS: cloud owner and private knowledge schema verified.',flush=True)
            reused=write_items(c,user,items)
            print('PASS: exact learning metadata and passage text verified.',flush=True)
        conn.commit()
    return reused

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--local-data',type=Path,default=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'JurisChron_AI')
    p.add_argument('--owner-email',required=True)
    p.add_argument('--ca-file',type=Path)
    p.add_argument('--apply',action='store_true')
    a=p.parse_args()
    email=a.owner_email.strip().lower()
    try:
        items=read_plan(a.local_data.resolve(),email)
        stats=summary(items)
        print('LEARNING STUDIO MIGRATION PREVIEW (counts only)')
        print(json.dumps(stats,indent=2))
        print('Original review states are retained as metadata. New cloud entries remain unpublished drafts.')
        if not a.apply:
            print('PREVIEW COMPLETE. No database connection, uploads or changes.')
            return
        require(items,'Nothing to import.')
        print('Destination: private Supabase project '+PROJECT+'. No original database or case records modified.')
        print('Close local Learning Studio/backend first. Only migrate material authorized for cloud storage.')
        if input('Type IMPORT LEARNING to copy the saved knowledge: ').strip()!='IMPORT LEARNING':
            print('Cancelled.');return
        cert=str(a.ca_file.resolve()) if a.ca_file else 'system'
        if a.ca_file:require(a.ca_file.is_file(),'Root certificate not found.')
        password=getpass('Supabase DATABASE password (hidden): ')
        require(password,'Database password required.')
        reused=migrate(items,email,password,cert)
        print('LEARNING IMPORT COMPLETED. Verified:',json.dumps(stats))
        print('Existing exact entries reused:',reused)
        print('No secret API key required. No model weights changed.')
    except Stop as e:
        print('IMPORT STOPPED:',e);sys.exit(1)
    except KeyboardInterrupt:
        print('Cancelled.');sys.exit(1)
    except Exception as e:
        print('IMPORT STOPPED:',type(e).__name__)
        code=getattr(e,'sqlstate',None)
        if not code and e.args and isinstance(e.args[0],dict):code=e.args[0].get('C')
        if isinstance(code,str) and re.fullmatch('[0-9A-Z]{5}',code):print('PostgreSQL SQLSTATE:',code)
        print('No original records modified. Cloud insert transaction is atomic; safe to retry exact entries.')
        sys.exit(1)

if __name__=='__main__':main()
