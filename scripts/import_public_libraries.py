"""Migrate the original public statute / judgment indexes; never read private cases.
Run from the desktop project. Preview is always shown before import and publication.
Only existing text indexes are copied. Original PDF files remain on the laptop.
"""
import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from getpass import getpass
from urllib.parse import urlsplit

from owner_migration_preview import db
from import_owner_workspace import PROJECT, MAX_DB, Stop, require, stable, plain, connect_pg
from import_learning_studio import guard, write_items, verify_item, json_text

MAX_BYTES = 48*1024**2
MAX_SOURCES = 500
MAX_CHUNKS = 40000

def official(url):
    if not isinstance(url,str) or len(url)>2000 or any(ord(x)<33 for x in url):
        return False
    try:
        u=urlsplit(url)
        h=u.hostname or ''
        return (u.scheme=='https' and not u.username and not u.password and
                u.port in (None,443) and (h.endswith('.gov.in') or h.endswith('.nic.in') or h in ('gov.in','nic.in')))
    except ValueError:
        return False

def locate(root, rel):
    found=[p for p in (root/rel,root/'backend'/rel) if p.is_file()]
    require(len(found)==1,'Expected one index at '+rel+'; found '+str(len(found))+'.')
    require(found[0].stat().st_size<=128*1024**2,'Local index exceeds migration limit.')
    return found[0]

def schema(c, table, columns):
    actual={r['name'] for r in c.execute('PRAGMA table_info("'+table+'")')}
    require(set(columns)<=actual,'Unsupported '+table+' schema; expected '+', '.join(columns)+'.')

def page_chunks(n, text):
    require(isinstance(n,int) and n>0,'Unexpected PDF page number.')
    text=plain(text)
    # Preserve every nonblank page, keeping page labels. Split only oversized pages.
    if not text.strip():return []
    return [('PDF page '+str(n)+(f' · part {i//6000+1}' if len(text)>6000 else ''),text[i:i+6000])
            for i in range(0,len(text),6000) if text[i:i+6000].strip()]

def provision_chunks(c,filename,pages):
    """Use original indexed headings and main-body anchors, not contents-page hits.
    Ambiguous headings are omitted from exact lookup, but page text is retained.
    """
    schema(c,'section_candidates',('filename','number','page_number','char_offset','heading'))
    rows=list(c.execute("""SELECT number,page_number,char_offset,heading FROM section_candidates
                           WHERE filename=? ORDER BY page_number,char_offset""",(filename,)))
    def pos(r):return r['page_number'],r['char_offset']
    rows=[r for r in rows if isinstance(r['page_number'],int) and isinstance(r['char_offset'],int)
          and r['page_number'] in pages and 0<=r['char_offset']<len(pages[r['page_number']])]
    anchor=next((pos(r) for r in rows if r['number']=='1' and re.search(
        r'short title|name and territory|title and extent of operation',str(r['heading']).lower())),None)
    if anchor is None and filename.casefold()=='ipc.pdf':
        for n,body in sorted(pages.items()):
            m=re.search(r'(?im)^[ \t]*1\s*\.\s*Title\s+and\s+extent\s+of\s+operation\s+of\s+the\s+Code\s*\.\s*(?:—|–|--)\s*This\s+Act\s+shall\s+be\s+called',body)
            if m:anchor=(n,m.start());break
    if anchor is None:return []
    end=(max(pages)+1,0)
    for p,body in sorted(pages.items()):
        if p<anchor[0]:continue
        for m in re.finditer(r'(?im)^\s*(?:THE\s+)?(?:(?:FIRST|SECOND|THIRD|FOURTH|FIFTH|SIXTH|SEVENTH|EIGHTH|NINTH|TENTH|ELEVENTH|TWELFTH)\s+SCHEDULE|SCHEDULE(?:\s+[IVX0-9]+)?)\s*[.\]]?\s*$',body):
            if anchor<(p,m.start())<end:end=(p,m.start())
    body_rows=[r for r in rows if anchor<=pos(r)<end]
    totals=Counter(r['number'] for r in body_rows)
    result=[]
    label='Article' if filename.casefold()=='constitution.pdf' else 'Section'
    for i,r in enumerate(body_rows):
        number=str(r['number'])
        if totals[r['number']]!=1 or not re.fullmatch(r'[1-9][0-9]{0,2}[A-Z]{0,3}',number):continue
        start=pos(r); stop=min((start[0]+1,0),end)
        if i+1<len(body_rows):
            nxt=body_rows[i+1]; nextnum=str(nxt['number'])
            if re.fullmatch(r'[1-9][0-9]{0,2}[A-Z]{0,3}',nextnum):
                a,b=int(re.match(r'\d+',number)[0]),int(re.match(r'\d+',nextnum)[0])
                if a<=b<=a+1 and start<pos(nxt):stop=min(pos(nxt),end)
        remaining=6000
        for p in range(start[0],min(stop[0],start[0]+4)+1):
            if p not in pages:break
            part=pages[p][start[1] if p==start[0] else 0:stop[1] if p==stop[0] else None]
            if part.strip():
                result.append((label+' '+number+' · PDF page '+str(p),part[:remaining]))
                remaining-=len(part[:remaining])
                if remaining<=0:break
    return result

def read_index(path,kind,email,stats):
    items=[]
    with closing(db(path)) as c:
        c.execute('BEGIN')
        if kind=='law':
            schema(c,'law_books',('filename','title','source_url'))
            schema(c,'law_pages',('filename','page_number','text'))
            books=c.execute('SELECT filename AS ident,title,source_url FROM law_books ORDER BY filename').fetchall()
            query='SELECT page_number,text AS body FROM law_pages WHERE filename=? ORDER BY page_number'
        else:
            schema(c,'judgments',('id','title','source_url'))
            schema(c,'pages',('judgment_id','page_number','body'))
            books=c.execute('SELECT id AS ident,title,source_url FROM judgments ORDER BY id').fetchall()
            query='SELECT page_number,body FROM pages WHERE judgment_id=? ORDER BY page_number'
        require(len(books)<=MAX_SOURCES,'Too many indexed sources.')
        identifiers=set()
        for book in books:
            ident=plain(str(book['ident']),500)
            require(ident and ident not in identifiers,'Duplicate index source ID.')
            identifiers.add(ident)
            if not official(book['source_url']):
                stats[kind+'_skipped_unverified_url']+=1
                continue
            title=plain(book['title'],500)
            require(title.strip(),'Missing source title.')
            chunks=[]; pages={}
            for row in c.execute(query,(book['ident'],)):
                n=row['page_number']; body=row['body'] if row['body'] is not None else ''
                require(n not in pages,'Duplicate page in public library.')
                chunks.extend(page_chunks(n,body));pages[n]=body
            if not chunks:
                stats[kind+'_skipped_empty']+=1
                continue
            stats[kind+'_pages']+=sum(bool(x.strip()) for x in pages.values())
            if kind=='law':
                exact=provision_chunks(c,ident,pages)
                chunks+=exact;stats['exact_provision_passages']+=len(exact)
            item={'id':stable('public-library-v1',email,kind,ident),
                  'type':kind,'title':title,'url':book['source_url'],
                  'chunks':chunks,
                  'meta':{'kind':'public_index','legacy_id':ident,'import_version':1,
                          'source_type':kind}}
            item['meta']['digest']=hashlib.sha256(json_text(item).encode()).hexdigest()
            item['created']=datetime.now(timezone.utc).isoformat()
            items.append(item)
        c.rollback()
    require(items,'No eligible official '+kind+' sources were found. No changes made.')
    stats[kind+'_sources']=len(items)
    return items

def plan(root,local,email):
    config=json.loads((local/'google_auth'/'config.json').read_text(encoding='utf-8-sig'))
    require(str(config.get('owner_email','')).strip().lower()==email,'Local owner email mismatch.')
    stats=Counter()
    items=read_index(locate(root,'legal_library/law_index.db'),'law',email,stats)
    items+=read_index(locate(root,'judgment_library/judgments.db'),'judgment',email,stats)
    n=sum(len(x['chunks']) for x in items)
    size=len(json_text(items).encode())
    require(len(items)<=MAX_SOURCES and n<=MAX_CHUNKS and size<=MAX_BYTES,'Import exceeds conservative limits; no changes made.')
    stats.update(cloud_sources=len(items),cloud_chunks=n,payload_bytes=size)
    return items,dict(stats)

def migrate(items,email,password,cert):
    with connect_pg(password,cert) as conn:
        with conn.cursor() as c:
            c.execute("SET LOCAL lock_timeout='10s'")
            c.execute("SET LOCAL statement_timeout='90s'")
            c.execute('SELECT pg_advisory_xact_lock(536198249)')
            owner=guard(c,email)
            print('PASS: verified owner and closed knowledge-table permissions.',flush=True)
            # Only append new sources or reuse exact already imported entries.
            # The same transaction publishes only the explicit allowlisted IDs.
            reused=0
            for i,x in enumerate(items,1):
                reused+=write_items(c,owner,[x])
                c.execute("SELECT status FROM jc_cloud.knowledge_sources WHERE id=%s AND created_by=%s",(x['id'],owner))
                require(c.fetchone()['status'] in ('draft','published'),'An imported source was archived; refusing to republish.')
                # Never publish a pre-existing source with altered metadata.
                c.execute("""UPDATE jc_cloud.knowledge_sources SET status='published',published_at=coalesce(published_at,now())
                             WHERE id=%s AND created_by=%s AND status='draft' AND studio_metadata->>'kind'='public_index'""",(x['id'],owner))
                print(f'Verified public source {i}/{len(items)}',flush=True)
            c.execute('SELECT pg_database_size(current_database()) AS n')
            require(c.fetchone()['n']<MAX_DB,'Cloud database safety limit reached; transaction rolled back.')
            for x in items:
                c.execute("SELECT status FROM jc_cloud.knowledge_sources WHERE id=%s AND created_by=%s",(x['id'],owner))
                require(c.fetchone()['status']=='published','Publication verification failed.')
            conn.commit()
    return reused

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--owner-email',required=True)
    p.add_argument('--ca-file',type=Path,required=True)
    p.add_argument('--apply',action='store_true')
    p.add_argument('--root',type=Path,default=Path.cwd())
    p.add_argument('--local-data',type=Path,default=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'JurisChron_AI')
    a=p.parse_args();email=a.owner_email.strip().lower()
    try:
        items,stats=plan(a.root.resolve(),a.local_data.resolve(),email)
        print('PUBLIC LAW AND JUDGMENT MIGRATION PREVIEW')
        print(json.dumps(stats,indent=2))
        for x in items:print(x['type']+': '+x['title']+' | '+x['url'])
        if not a.apply:print('PREVIEW ONLY. Nothing changed.');return
        print('Only reviewed PUBLIC law and judgment text may be shared with all verified JurisChron users.')
        print('Check the source list and ensure all material is lawful to share, with no confidential or restricted records. Official URLs alone do not prove accuracy or permission.')
        print('Non-official URLs and blank sources are skipped. Learning Studio drafts and case records are untouched.')
        if input('Type PUBLISH PUBLIC LIBRARIES to approve all listed sources: ').strip()!='PUBLISH PUBLIC LIBRARIES':
            print('Cancelled. Nothing uploaded.');return
        require(a.ca_file.is_file(),'TLS certificate file not found.')
        password=getpass('Supabase DATABASE password (hidden): ')
        require(password,'Database password required.')
        reused=migrate(items,email,password,str(a.ca_file.resolve()))
        print('PUBLIC LIBRARIES IMPORT COMPLETED. Verified:',json.dumps(stats))
        print('Exact previously imported sources reused:',reused)
        print('No original files, Learning Studio drafts or case records changed. No model weights changed.')
    except Stop as e:print('IMPORT STOPPED:',e);sys.exit(1)
    except KeyboardInterrupt:print('Cancelled.');sys.exit(1)
    except Exception as e:
        print('IMPORT STOPPED:',type(e).__name__)
        code=getattr(e,'sqlstate',None)
        if not code and e.args and isinstance(e.args[0],dict):code=e.args[0].get('C')
        if isinstance(code,str) and re.fullmatch('[0-9A-Z]{5}',code):print('PostgreSQL SQLSTATE:',code)
        print('No local files modified; uncommitted cloud changes rolled back. Exact import can be retried.')
        sys.exit(1)

if __name__=='__main__':main()
