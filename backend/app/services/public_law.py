"""Read-only public statute retrieval. No owner or member case database access."""
import io,json,re,os,logging,hashlib
from pathlib import Path
from datetime import date
from urllib.parse import urlsplit

LOG=logging.getLogger(__name__)
VERSION=1
CATALOG={
    'IPC': ('Indian Penal Code, 1860','https://www.indiacode.nic.in/bitstream/123456789/4219/1/THE-INDIAN-PENAL-CODE-1860.pdf',511,'201'),
    'BNS': ('Bharatiya Nyaya Sanhita, 2023','https://www.indiacode.nic.in/bitstream/123456789/20062/1/a2023-45.pdf',358,'238'),
}
GAZETTE='https://bprd.mha.gov.in/uploads/pdf/2024052146.pdf'
# Curated paraphrases, checked against the cited India Code pages on 2026-12-21.
# Never label these as verbatim statutory text.
EXPLAIN_EVIDENCE='A person who knows or reasonably believes an offence occurred may be liable for deliberately removing evidence or knowingly giving false information, intending to protect the offender from legal punishment.'
PENALTY_EVIDENCE='The maximum depends on the underlying offence: up to 7 years plus liability to fine if it is punishable by death; up to 3 years plus liability to fine if it is punishable by life imprisonment or imprisonment extending to 10 years; otherwise up to one-quarter of the maximum imprisonment for that offence, a fine, or both.'
STARTER={
 ('IPC','201'):(90,'Disappearance of evidence or false information to protect an offender',EXPLAIN_EVIDENCE,PENALTY_EVIDENCE,'BNS section 238 is the corresponding provision.'),
 ('IPC','202'):(90,'Intentional failure to report an offence when legally required','If a person knows or reasonably believes an offence occurred and deliberately fails to provide information they are legally obliged to provide, this provision may apply.','Up to six months in prison, a fine, or both.','Corresponding provision: BNS section 239.'),
 ('IPC','203'):(91,'Giving false information about an offence','A person who knows or reasonably believes an offence occurred may be liable for giving information about it that they know or believe is false.','Up to two years in prison, a fine, or both.','Corresponding provision: BNS section 240.'),
 ('IPC','302'):(136,'Punishment for murder','This section concerns punishment for the offence of murder; a reference to the section does not establish guilt.','Death or life imprisonment, with liability to a fine.','The corresponding punishment provision is principally BNS section 103(1).'),
 ('BNS','238'):(75,'Disappearance of evidence or false information to protect an offender',EXPLAIN_EVIDENCE,PENALTY_EVIDENCE,'Corresponding earlier provision: IPC section 201.'),
 ('BNS','239'):(75,'Intentional failure to report an offence when legally required','A person who knows or reasonably believes an offence occurred may be liable for deliberately withholding information they are legally obliged to provide.','Up to six months in prison, a fine, or both.','Corresponding earlier provision: IPC section 202.'),
 ('BNS','240'):(75,'Giving false information about an offence','A person who knows or reasonably believes an offence occurred may be liable for providing information about it that they know or believe is false.','Up to two years in prison, a fine, or both.','Corresponding earlier provision: IPC section 203.'),
 ('BNS','358'):(108,'Repeal and savings','The BNS repeals the IPC while preserving specified earlier liabilities, penalties, investigations and proceedings under the former Code.','',''),
}
# Do not include the same number under a different Act without identification.
ACT=r'(?:Indian\s+Penal\s+Code|I\.?\s*P\.?\s*C\.?|Bharatiya\s+Nyaya\s+Sanhita|B\.?\s*N\.?\s*S\.?|IPC|BNS|BNSS|CrPC|CPC|BSA|Indian\s+Evidence\s+Act|Evidence\s+Act|Constitution|IT\s+Act)'
ACT_RE=re.compile(r'(?<![\w])('+ACT+r')(?![A-Za-z])',re.I)
SECTION=r'(?:sections?|sec\.?|s\.|article|धारा|कलम)\s*'
NUM=r'(\d{1,4}[A-Za-z]?)(?![A-Za-z0-9])'
AFTER=re.compile(r'(?<!\w)('+ACT+r')(?![A-Za-z])\s*(?:[-,:]\s*)?(?:'+SECTION+r')?'+NUM,re.I)
BEFORE=re.compile(r'(?<![\w/])(?:'+SECTION+r')?'+NUM+r'\s*(?:of\s+(?:the\s+)?)?('+ACT+r')(?![A-Za-z])',re.I)
BARE=re.compile(r'\b(?:section|sec\.?|article)\s*\d{1,4}[A-Za-z]?\b|(?:धारा|कलम)\s*\d{1,4}',re.I)
PENALTY_Q=re.compile(r'\b(?:punishment|penalty|sentence|imprisonment|fine|jail)\b|शिक्षा|सजा',re.I)
FOLLOW_PENALTY=re.compile(r'^(?:(?:what(?: is| about)?|tell me|and|how much)\s+)?(?:the\s+)?(?:punishment|penalty|sentence|imprisonment|fine|jail)(?:\s+(?:for (?:it|this|that)|please))?[?!.\s]*$',re.I)

def act_key(s):
    s=re.sub(r'[.\s]','',s).upper()
    return {'INDIANPENALCODE':'IPC','BHARATIYANYAYASANHITA':'BNS'}.get(s,s)

def references(q):
    fwd=list(AFTER.finditer(q))
    hits=[(m.start(),act_key(m[1]),m[2].upper()) for m in fwd]
    used=[m.span(2) for m in fwd]
    hits += [(m.start(),act_key(m[2]),m[1].upper()) for m in BEFORE.finditer(q) if m.span(1) not in used]
    return list(dict.fromkeys((a,n) for _,a,n in sorted(hits)))

def root():
    return Path(__file__).resolve().parents[2]/'public_statutes'

def public_source(act,num,page,text):
    title,url,_,_=CATALOG[act]
    return {'label':'S1','document_id':'public-law:'+act+':'+num,'filename':title+' — Section '+num,
            'page':page,'text':text,'source_url':url+'#page='+str(page),'source_kind':'public_statute','act':act,'section':num,'primary':True}

def cache_entries():
    path=root()/'index.json'
    try:
        if path.stat().st_size>30*1024*1024:return {}
        raw=json.loads(path.read_text(encoding='utf-8'))
        if raw.get('version')!=VERSION:return {}
        entries=raw.get('entries',{})
        return entries if isinstance(entries,dict) else {}
    except (OSError,ValueError,AttributeError):return {}

def count():
    entries=cache_entries()
    return len(set(entries)|{a+':'+n for a,n in STARTER})

def describe(act,num,question):
    if act not in CATALOG:
        return 'I do not have a verified source for '+act+' in this public statute collection. Please provide the official Act or check India Code. I will not guess the content.',[]
    title,url,maxnumber,_=CATALOG[act]
    entry=STARTER.get((act,num))
    if entry:
        page,heading,meaning,penalty,related=entry
        text=meaning+(' '+penalty if penalty else '')
        answer='**'+act+' Section '+num+' — '+heading+'**\n\n'
        answer+=(penalty if PENALTY_Q.search(question) and penalty else meaning+('\n\n**Punishment:** '+penalty if penalty else ''))+' [S1]'
        if related:answer+='\n\n'+related
        answer+='\n\nSource: '+title+', section '+num+' (India Code, PDF page '+str(page)+'). The answer is a plain-language paraphrase, not a quotation.'
        sources=[public_source(act,num,page,text)]
        mapping={('IPC','201'):('BNS','238'),('IPC','202'):('BNS','239'),('IPC','203'):('BNS','240'),('BNS','238'):('IPC','201'),('BNS','239'):('IPC','202'),('BNS','240'):('IPC','203')}
        mate=mapping.get((act,num))
        if mate:
            other=STARTER[mate]
            secondary=public_source(mate[0],mate[1],other[0],other[2])
            secondary['label']='S2';secondary['primary']=False
            sources.append(secondary)
            answer=answer.replace(related,related+' [S2]')
        elif (act,num)==('IPC','302'):
            secondary=public_source('BNS','103',45,'BNS section 103(1) concerns punishment for murder.')
            secondary['label']='S2';secondary['primary']=False
            sources.append(secondary)
            answer=answer.replace(related,related+' [S2]')
    else:
        entry=cache_entries().get(act+':'+num)
        if not isinstance(entry,dict) or not isinstance(entry.get('page'),int) or not isinstance(entry.get('text'),str) or not isinstance(entry.get('title'),str):
            return ('I could not retrieve a reliable text for **'+act+' Section '+num+'** from the local official-law collection. This does not establish that the section is nonexistent. Check the full Act on India Code: '+url+'.'),[]
        page=entry['page'];heading=entry['title'];text=entry['text']
        if not (1<=page<=2000 and 5<=len(heading)<=300 and 20<=len(text)<=2500):
            return 'The cached section could not be validated. Check the official Act: '+url+'.',[]
        answer='**'+act+' Section '+num+' — '+heading+'**\n\n**Retrieved statutory excerpt** [S1]\n\n> '+text[:1100]+('…' if len(text)>1100 else '')+'\n\nSource: '+title+', PDF page '+str(page)+'. Check the complete provision, amendments and commencement before relying on it.'
        sources=[public_source(act,num,page,text)]
    if act=='IPC':
        answer+='\n\nThe BNS generally replaced the IPC on 1 July 2024, subject to commencement exceptions and repeal/savings rules. The date of the alleged conduct and other legal circumstances matter.'
    elif act=='BNS':
        answer+='\n\nCheck commencement, amendments and transitional rules before applying the provision to a case.'
    answer+=' This is general legal information, not a finding of guilt or legal applicability.'
    return answer,sources

def lookup(question,turns=(),allow_bare=True):
    refs=references(question)
    if not refs and turns and FOLLOW_PENALTY.fullmatch(question.strip()):
        last=turns[-1]
        prior=[(s.get('act'),s.get('section')) for s in last.get('sources',[]) if s.get('source_kind')=='public_statute' and s.get('primary',True)]
        if len(prior)==1 and all(isinstance(v,str) for v in prior[0]):refs=prior
    if not refs:
        if allow_bare and BARE.search(question):
            return {'status':'clarification_required','answer':'Which Act do you mean? Please include the law name, for example IPC Section 201 or BNS Section 238. The same section number can mean different things in different Acts.','sources':[]}
        return None
    parts=[];sources=[]
    for act,num in refs[:5]:
        answer,src=describe(act,num,question)
        if src:
            labels={item['label']:'S'+str(len(sources)+i+1) for i,item in enumerate(src)}
            answer=re.sub(r'\[(S\d+)\]',lambda m:'['+labels.get(m[1],m[1])+']',answer)
            for item in src:item['label']=labels[item['label']]
            sources.extend(src)
        parts.append(answer)
    return {'status':'retrieved' if sources else 'not_found','answer':'\n\n---\n\n'.join(parts),'sources':sources}

# Extract the actual numbered provision heading, not table-of-contents
# number/title pairs. Require the characteristic title-to-body delimiter.
HEAD=re.compile(r'(?m)^[ \t]*(?:\d+\s*\*\s*\[\s*)?(\d{1,3}[A-Z]{0,2})\.\s*([^\n]{3,220}?(?:\n(?!\s*\d{1,3}[A-Z]{0,2}\.)[^\n]{0,180}){0,2}?)\s*(?:\.\s*(?:—|–|--+)|\s+—)\s*',re.UNICODE)
BAD_TITLE=re.compile(r'\b(?:subs\.|ins\.|amendment act|vide act|omitted by|repealed by|footnote)\b|\bCHAPTER\b',re.I)
def extract_sections(pages,act):
    title,url,limit,anchor=CATALOG[act]
    # Join pages with explicit start offsets. Keep page citations even when a heading wraps.
    offsets=[];pos=0
    for page in pages:offsets.append(pos);pos+=len(page)+1
    full='\n'.join(pages)
    from bisect import bisect_right
    hits=[]
    for m in HEAD.finditer(full):
        n=m[1];num=int(re.match(r'\d+',n).group());heading=' '.join(m[2].split())
        if not 1<=num<=limit or len(heading)>220 or BAD_TITLE.search(heading):continue
        if re.search(r'\b\d{1,3}[A-Z]{0,2}\.\s+[A-Z]',heading) or len(heading.split())>35:continue
        hits.append((m,n,(num,n[len(str(num)):]),heading))
    # Select a strictly increasing chain to reject footnotes/duplicates and TOC.
    if not hits:return {}
    dp=[1]*len(hits);prev=[-1]*len(hits)
    for i,(_,n,key,_) in enumerate(hits):
        for j in range(i):
            if hits[j][2]<key and dp[j]+1>dp[i]:dp[i]=dp[j]+1;prev[i]=j
    i=max(range(len(dp)),key=lambda j:dp[j]);chain=[]
    while i!=-1:chain.append(hits[i]);i=prev[i]
    chain.reverse()
    result={}
    for i,(m,n,key,heading) in enumerate(chain):
        end=chain[i+1][0].start() if i+1<len(chain) else len(full)
        body_raw=full[m.end():end]
        if i+1<len(chain):
            next_number=chain[i+1][1]
            # IPC PDFs sometimes print a standalone number/title immediately
            # before the actual next numbered provision.
            body_raw=re.sub(r'(?m)^[ \t]*'+re.escape(next_number)+r'\.\s*\n[^\n]{0,240}\s*$', '',body_raw)
        body=' '.join(body_raw.split())
        if len(body)<20:continue
        page=bisect_right(offsets,m.start(1))
        # An excerpt, not the whole statute; keep its actual start page.
        result[act+':'+n]={'page':page,'title':heading,'text':body[:2200]}
    return result

def download_one(act):
    """Download ONLY known public official URLs; no user question/data is sent."""
    import httpx
    from pypdf import PdfReader
    title,url,limit,anchor=CATALOG[act]
    raw=bytearray()
    with httpx.Client(timeout=httpx.Timeout(18,connect=8),follow_redirects=False,trust_env=True) as c:
        with c.stream('GET',url,headers={'User-Agent':'JurisChron public statute index/1.0'}) as r:
            r.raise_for_status()
            for block in r.iter_bytes():
                raw.extend(block)
                if len(raw)>25*1024*1024:raise ValueError('PDF too large')
    if not raw.startswith(b'%PDF-'):raise ValueError('not a PDF')
    pdf=PdfReader(io.BytesIO(raw),strict=False)
    if pdf.is_encrypted or len(pdf.pages)>1500:raise ValueError('unusable PDF')
    pages=[p.extract_text() or '' for p in pdf.pages]
    cover=' '.join(pages[:2]).lower()
    required='indian penal code' if act=='IPC' else 'bharatiya nyaya sanhita'
    if required not in cover:raise ValueError('unexpected official PDF title')
    entries=extract_sections(pages,act)
    check=entries.get(act+':'+anchor,{})
    if len(entries)<100 or 'evidence' not in check.get('title','').lower() or 'false information' not in check.get('title','').lower():
        raise ValueError('section extraction incomplete or anchor mismatch')
    return bytes(raw),entries

def refresh():
    """Installer-only: cache validated public PDFs and exact section index."""
    from concurrent.futures import ThreadPoolExecutor
    base=root();base.mkdir(parents=True,exist_ok=True)
    existing=cache_entries();good=dict(existing)
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending={a:pool.submit(download_one,a) for a in CATALOG}
        for act,future in pending.items():
            try:
                raw,entries=future.result()
                tmp=base/(act+'.pdf.tmp');tmp.write_bytes(raw);tmp.replace(base/(act+'.pdf'))
                good={k:v for k,v in good.items() if not k.startswith(act+':')}
                good.update(entries)
                print('PASS:',act,'official PDF indexed:',len(entries),'sections',flush=True)
            except Exception as exc:
                print('NOTE:',act,'full PDF not indexed ('+type(exc).__name__+'). Verified starter entries and any previous public index remain available.',flush=True)
    if good!=existing:
        tmp=base/'index.json.tmp';tmp.write_text(json.dumps({'version':VERSION,'indexed_date':date.today().isoformat(),'entries':good},ensure_ascii=False),encoding='utf-8');tmp.replace(base/'index.json')
    print('Publicly sourced indexed/curated provisions:',count(),flush=True)

# JC_CONSTITUTION_CONTEXT_V1
from backend.app.services import legal_context as _jc_context
_jc_original_references=references
_jc_original_describe=describe
_jc_original_count=count

def references(q):
    return _jc_context.refs_for(q,_jc_original_references)

def describe(act,num,question):
    if act=='CONSTITUTION':
        if num=='191':return _jc_context.article_191(question)
        return ('I could not establish the full wording of Constitution of India Article '+num+' from the curated collection. This does not mean that the article does not exist. Search the full official Constitution: '+_jc_context.URL,[])
    return _jc_original_describe(act,num,question)

def count():
    return _jc_original_count()+1
