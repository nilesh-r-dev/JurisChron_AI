"""Read-only access to dedicated public indexes and owner-published learning.
No private case or identity database is consulted by this module.
"""
import os, re, sqlite3, time, unicodedata
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit
from backend.app.services import public_law

ROOT=Path(__file__).resolve().parents[3]
STOP=set("the a an is are what which how why when where tell me about please explain describe define and or do does did in to for this that it on of find search judgments judgment cases case law legal information simply meaning summary".split())
LAW_CUE=re.compile(r'\b(?:law|legal|statute|act|section|article|judgments?|precedents?|ipc|bns|bnss|crpc|cpc|bsa|constitution|court|breach of contract|cheque dishonou?r|criminal offence|contract law|fundamental rights|bail|murder|theft|negligence|evidence act)\b|कायदा|कलम|धारा|न्यायालय',re.I)
RISK=re.compile(r'\b(?:medical|medicine|diagnos\w*|treatment|dose|dosage|financial|invest\w*|tax|stock|loan|suicid\w*|self.harm|weapon|explosive|emergency|today|current|latest|weather|election|live|password|token|secret)\b',re.I)
JUDGMENT_CUE=re.compile(r'\b(?:judgments?|precedents?|case law|court decisions?|rulings?)\b',re.I)
BLOCKED=re.compile(r'(?<!\w)(?:fuck(?:ing)?|shit|bullshit|motherfucker|bitch|asshole|madarchod|bhenchod|chutiya|मादरचोद|बहनचोद|चूतिया)(?!\w)',re.I)

def mask(s):return BLOCKED.sub(lambda m:'*'*len(m.group()),str(s or ''))
def normalized(s):return ' '.join(unicodedata.normalize('NFKC',s).casefold().split()).rstrip(' ?!.')
def terms(s):
    s=unicodedata.normalize('NFKC',s).casefold()
    s=''.join(c if c.isalnum() or unicodedata.category(c).startswith('M') else ' ' for c in s)
    return list(dict.fromkeys(w for w in s.split() if 1<len(w)<=80 and w not in STOP))[:12]
def fts(words):return ' OR '.join('"'+w.replace('"','""')+'"' for w in words)
def learning_path():return Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'JurisChron_AI'/'learning_studio.db'
def index_path(kind):
    rel={'law':Path('legal_library/law_index.db'),'judgments':Path('judgment_library/judgments.db')}[kind]
    choices=[ROOT/rel,ROOT/'backend'/rel]
    found=[p for p in choices if p.is_file()]
    return found[0] if len(found)==1 else None

@contextmanager
def ro(path):
    if path is None or not path.is_file():yield None;return
    c=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=2)
    try:
        c.row_factory=sqlite3.Row;c.execute('PRAGMA query_only=ON')
        end=time.monotonic()+3
        c.set_progress_handler(lambda:int(time.monotonic()>end),10000)
        yield c
    finally:c.close()

def official(url):
    if not isinstance(url,str):return False
    try:
        u=urlsplit(url);h=u.hostname or ''
        return u.scheme=='https' and not u.username and not u.password and u.port in (None,443) and (h.endswith('.gov.in') or h.endswith('.nic.in') or h=='sci.gov.in')
    except ValueError:return False

def source(kind,ident,title,page,body,url=None,**extra):
    try:page=int(page or 0)
    except (ValueError,TypeError):page=0
    return {'label':'S1','document_id':kind+':'+str(ident),'filename':mask(title)[:240],
            'page':max(0,page),'text':mask(body)[:1500],'source_kind':kind,
            **({'source_url':url} if official(url) else {}),**extra}

def response(sources,heading,empty):
    sources=sources[:6]
    if not sources:return {'status':'not_found','answer':empty,'sources':[]}
    for i,s in enumerate(sources):s['label']='S'+str(i+1)
    body='\n\n'.join('**'+s['filename']+'** ['+s['label']+']\n\n'+s['text'] for s in sources)
    return {'status':'retrieved','answer':heading+'\n\n'+body,'sources':sources}

def lesson(q):
    try:
        with ro(learning_path()) as c:
            if c is None:return None
            r=c.execute("SELECT id,answer,source_note FROM ls_lessons WHERE question_key=? AND state='published' LIMIT 1",(normalized(q),)).fetchone()
            if r:
                s=source('published_learning',r['id'],'Owner-reviewed teaching entry',0,r['answer'],source_reference=mask(r['source_note']) or 'Owner teaching chat')
                return {'status':'retrieved','answer':mask(r['answer'])+' [S1]\n\nOwner-reviewed teaching entry; not independently verified.','sources':[s]}
    except (sqlite3.Error,OSError):pass
    return None

def learning_search(q,strict=False):
    words=terms(q)
    if not words or (strict and len(words)<2):return []
    try:
        with ro(learning_path()) as c:
            if c is None:return []
            web_table = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ls_web_sources'").fetchone()
            exclude_web = " AND NOT EXISTS (SELECT 1 FROM ls_web_sources w WHERE w.document_id=d.id)" if web_table else ""
            rows=c.execute("""SELECT d.id,d.filename,p.location,p.text FROM ls_passages p JOIN ls_documents d ON d.id=p.document_id
            WHERE ls_passages MATCH ? AND d.state='published'""" + exclude_web + " ORDER BY bm25(ls_passages) LIMIT 20",(fts(words),)).fetchall()
            out=[]
            for r in rows:
                # Match full words, including words beyond the first twelve in a passage.
                normalized_text=unicodedata.normalize('NFKC',r['text']+' '+r['filename']).casefold()
                hits=sum(bool(re.search(r'(?<!\w)'+re.escape(w)+r'(?!\w)',normalized_text)) for w in words)
                if strict and hits<len(words):continue
                out.append(source('published_learning',r['id'],r['filename'],0,r['text'],source_reference=mask(r['location'])))
                if len(out)>=4:break
            return out
    except (sqlite3.Error,OSError):return []

# The previously installed judgment library has this exact FTS schema.
def judgment_search(q):
    words=terms(q)
    if not words:return []
    try:
        with ro(index_path('judgments')) as c:
            if c is None:return []
            rows=c.execute("""SELECT j.id,j.title,j.source_url,p.page_number,p.body
                FROM pages p JOIN judgments j ON j.id=p.judgment_id
                WHERE pages MATCH ? ORDER BY bm25(pages,0,0,1.2,1) LIMIT 35""",(fts(words),)).fetchall()
            results=[]
            for r in rows:
                if not official(r['source_url']):continue
                results.append(source('public_judgment',r['id'],r['title'],r['page_number'],excerpt(r['body'],words),r['source_url']))
                if len(results)>=6:break
            return results
    except (sqlite3.Error,OSError):return []

def excerpt(text,words):
    text=' '.join(str(text or '').split())
    low=text.casefold();positions=[low.find(w) for w in words if w in low]
    i=max(0,min(positions)-180) if positions else 0
    return ('…' if i else '')+text[i:i+1050]+('…' if i+1050<len(text) else '')

# Only these known public-index table/column names are allowed; unknown schema fails closed.
def law_schema(c):
    def columns(t):return {r['name'] for r in c.execute('PRAGMA table_info("'+t+'")')}
    def pick(cols,names):return next((x for x in names if x in cols),None)
    for b in ('law_books','law_documents','books','laws','acts','documents'):
        bc=columns(b);bid=pick(bc,('id','book_id','law_id','document_id','act_id'));title=pick(bc,('title','act','name','filename'));url=pick(bc,('source_url','url','official_url'))
        if not all((bid,title,url)):continue
        for p in ('law_pages','pages','book_pages'):
            pc=columns(p);fk=pick(pc,('book_id','law_id','document_id','law_book_id','act_id'));pg=pick(pc,('page_number','pdf_page','page'));body=pick(pc,('body','text','content','page_text'))
            if all((fk,pg,body)):return b,bid,title,url,p,fk,pg,body
    return None

ACT_NAMES={'IPC':('indian penal code',),'BNS':('bharatiya nyaya sanhita',),'BNSS':('bharatiya nagarik suraksha sanhita',),'CRPC':('code of criminal procedure',),'CPC':('code of civil procedure',),'BSA':('bharatiya sakshya adhiniyam',),'INDIANEVIDENCEACT':('indian evidence act',),'EVIDENCEACT':('indian evidence act',),'CONSTITUTION':('constitution of india',),'ITACT':('information technology act',)}
def law_search(q,ref=None):
    words=terms(q)
    if ref:words=[ref[1]]
    if not words:return []
    try:
        with ro(index_path('law')) as c:
            if c is None:return []
            schema=law_schema(c)
            if not schema:return []
            b,bid,title,url,p,fk,pg,body=schema
            # SQL identifiers originate solely in the hard-coded allowlist above.
            select=f'SELECT b."{bid}" AS ident,b."{title}" AS title,b."{url}" AS url,p."{pg}" AS page,p."{body}" AS body FROM "{p}" p JOIN "{b}" b ON p."{fk}"=b."{bid}"'
            args=['%'+w+'%' for w in words]
            where=' OR '.join(f'LOWER(p."{body}") LIKE ?' for _ in words)
            if ref:
                names=ACT_NAMES.get(ref[0],())
                if not names:return []
                where='('+where+') AND ('+' OR '.join(f'LOWER(b."{title}") LIKE ?' for _ in names)+')'
                args+=['%'+n+'%' for n in names]
            rows=c.execute(select+' WHERE '+where+' LIMIT 600',args)
            ranked=[]
            for r in rows:
                if not official(r['url']):continue
                bodytext=str(r['body'] or '')
                if ref:
                    # Require a numbered provision heading, not a cross-reference or TOC alone.
                    pat=r'(?im)^\s*(?:(?:section|article)\s+)?'+re.escape(ref[1])+r'\s*[.:-]\s*[^\n]{3,240}(?:—|–|--|\n\s*\(1\))'
                    match=re.search(pat,bodytext)
                    if not match:continue
                    chunk=bodytext[match.start():match.start()+1100]
                    score=10
                else:
                    score=sum(bool(re.search(r'(?<!\w)'+re.escape(w)+r'(?!\w)',bodytext,re.I)) for w in words)
                    if not score:continue
                    chunk=excerpt(bodytext,words)
                ranked.append((score,source('public_statute',r['ident'],r['title'],r['page'],chunk,r['url'],**({'act':ref[0],'section':ref[1],'primary':True} if ref else {}))))
            ranked.sort(key=lambda x:-x[0])
            return [s for _,s in ranked[:4]]
    except (sqlite3.Error,OSError):return []

def legal(q,turns=(),allow_bare=True,force=False,generic=True):
    direct=public_law.lookup(q,turns,allow_bare)
    if direct and direct['status']!='not_found':return direct
    refs=public_law.references(q)
    if direct and refs:
        if len(refs)!=1:return direct # do not combine unknown provisions or falsely claim coverage
        items=law_search(q,refs[0])
        if not items:return direct
        return response(items,'Matching numbered provision from the public-law index. Check the full official Act and amendments.','No matching verified provision.')
    if not force and (not generic or not LAW_CUE.search(q)):return None
    if JUDGMENT_CUE.search(q):return judgments(q)
    return response(law_search(q),'Public statutory source excerpts, not a determination of applicability. Check the full official source and amendments.','No reliable matching passage in the available public law indexes. I will not guess the legal rule.')

def judgments(q):
    ret=response(judgment_search(q),'Matching public court-record excerpts. Read the complete judgment before relying on it.','No matching public judgments in the available index.')
    groups={}
    for s in ret['sources']:
        key=s['document_id'];j=groups.setdefault(key,{'judgment_id':key,'title':s['filename'],'source_url':s.get('source_url'),'matches':[]})
        j['matches'].append({'pdf_page':s['page'],'excerpt':s['text'],'source_url':s.get('source_url')})
    ret['results']=list(groups.values())
    return ret

def learned(q,explicit=False):
    # Explicit knowledge searches can retrieve legal documents but never serve
    # an owner teaching entry as a verified legal rule.
    risky=bool(LAW_CUE.search(q) or RISK.search(q))
    if not risky:
        result=lesson(q)
        if result:return result
    if not explicit and risky:return None
    sources=learning_search(q,strict=not explicit)
    if not sources and not explicit:return None
    return response(sources,'Published Learning Studio reference passages; owner-approved, not independently verified.','No matching published learning material.')

def counts():
    out={'law_books':0,'judgments':0,'published_documents':0,'published_lessons':0,'law_index_status':'missing_or_unsupported','judgment_index_status':'missing_or_unsupported','learning_status':'missing_or_unsupported'}
    for kind in ('law','judgments','learning'):
        try:
            with ro(learning_path() if kind=='learning' else index_path(kind)) as c:
                if c is None:continue
                if kind=='law':
                    s=law_schema(c)
                    if not s:continue
                    b,bid,title,url,*_=s
                    out['law_books']=sum(official(r[0]) for r in c.execute(f'SELECT "{url}" FROM "{b}"'))
                    out['law_index_status']='readable'
                if kind=='judgments':
                    out['judgments']=sum(official(r[0]) for r in c.execute('SELECT source_url FROM judgments'))
                    c.execute('SELECT page_number,body,judgment_id FROM pages LIMIT 0')
                    out['judgment_index_status']='readable'
                if kind=='learning':
                    out['published_documents']=c.execute("SELECT COUNT(*) FROM ls_documents WHERE state='published'").fetchone()[0]
                    out['published_lessons']=c.execute("SELECT COUNT(*) FROM ls_lessons WHERE state='published'").fetchone()[0]
                    out['learning_status']='readable'
        except (sqlite3.Error,OSError):pass
    out['starter_public_sections']=public_law.count()
    return out

# JC_WEBSITE_LEARNING_V1: imported pages use their source URLs and review status.
from backend.app.services import website_learning as _web
_original_website_legal = legal
_original_website_learned = learned

def legal(q,turns=(),allow_bare=True,force=False,generic=True):
    result = _original_website_legal(q,turns,allow_bare,force,generic)
    # Exact provisions must still pass the existing exact-law validation.
    # Private case queries never activate generic website fallback.
    if generic and result and result.get('status')=='not_found' and not public_law.references(q):
        sources = _web.search_published(__import__(__name__,fromlist=['']),q,legal=True)
        if sources:
            return response(sources,'Owner-approved official website excerpts. Confirm full Act, amendments and applicability.','No matching official website passage.')
    return result

def learned(q,explicit=False):
    result = _original_website_learned(q,explicit)
    if result and result.get('sources'):return result
    if RISK.search(q):return result
    if LAW_CUE.search(q) and not explicit:return result
    sources = _web.search_published(__import__(__name__,fromlist=['']),q,legal=bool(LAW_CUE.search(q)))
    if sources:
        return response(sources,'Published website references; owner-reviewed, not independently fact-verified.','No matching published website passage.')
    return result
