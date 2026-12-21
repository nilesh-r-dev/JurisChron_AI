"""Read-only owner case retrieval; no new database, account route or model."""
import asyncio, logging, math, re, unicodedata
from collections import Counter
from uuid import UUID

LOG=logging.getLogger(__name__)
# These describe retrieval terms, not specimen facts or question/answer pairs.
STOP=set('a an and are about above as at be been by can could case did do does document explain file for from give had has have he her here him his how i in is it its me my of on or our please record s say she show so tell than that the their them then there these they this those to us was were what when where which who whom whose why will with would you your more detail details information selected uploaded previous'.split())
ROLES=('petitioner','respondent','plaintiff','defendant','claimant','appellant','accused','complainant','applicant','opponent','witness')
ROLE=re.compile(r'\b('+'|'.join(ROLES)+r')s?\b',re.I)
CASE_CUE=re.compile(r'\b(?:this|that|selected|above|previous|uploaded|my|the)\s+(?:case|document|record|evidence|file|matter|dispute)|\b(?:petitioner|respondent|plaintiff|defendant|claimant|appellant|accused|complainant|applicant|witness|annexure|exhibit|invoice|receipt|hearing|repayment|loan|transfer|evidence|delivery|inspection|settlement|case number|case id|case no)\b',re.I)
REFERENCE=re.compile(r'\b[A-Z]{2,12}[-/]\d+[A-Z0-9/-]*\b',re.I)
EXPLICIT_GENERAL=re.compile(r'\b(?:general question|unrelated question|in general|machine learning|artificial intelligence|deep learning|neural network|photosynthesis|python programming|capital of|weather forecast|bread rise|what is ai|what is pdf|who are you|tell me about yourself)\b',re.I)
LAW_REFERENCE=re.compile(r'\b(?:ipc|crpc|bns|bnss|cpc|bsa|article|section)\s*(?:no\.?\s*)?\d+[a-z]?\b|\b(?:what is|define|explain)\s+(?:the\s+)?(?:constitution|indian penal code|bharatiya nyaya sanhita|contract law)\b',re.I)
GENERAL_LEGAL=re.compile(r'\b(?:which law|what law|what does (?:the |indian )?law|legal definition|meaning of (?:the word )?|how (?:do|can|should) i|how to file|find (?:judgments|judgements|precedents))\b',re.I)
GREETING=re.compile(r'^(?:hi+|hey+|hello+|good (?:morning|evening|afternoon)|thanks|thank you|ok(?:ay|ey)?|namaste)[\s!?.]*$',re.I)
REFERENTIAL=re.compile(r'\b(?:he|she|him|her|his|their|they|them|it|that person|this person|that amount|this amount|that date|the same|above answer|previous question|above question)\b|^(?:why|what about it|tell me more|more details|explain more|explain it|explain this|what is this|what does that mean|i (?:cannot|can.t|do not|don.t) understand)[\s!?.]*$',re.I)
VAGUE=re.compile(r'^(?:why|what|what is this|what does that mean|tell me more|more details|explain more|explain it|explain this|above question|previous question|i (?:cannot|can.t|do not|don.t) understand)[\s!?.]*$',re.I)
EXPLAIN=re.compile(r'\b(?:why|explain|describe|compare|difference|reason|relationship|impact)\b',re.I)
ALIASES={
    'paid':('pay','payment','transfer','received','reconciled','repayment'),
    'payment':('paid','transfer','received','reconciled','receipt'),
    'repay':('repayment','repaid','repayable','due'),
    'repayment':('repay','repaid','due'),
    'amount':('inr','rupees','rs','value','total','price','sum'),
    'date':('dated','scheduled','due','recorded'),
    'allegation':('alleges','claims','states','disputes'),
    'allegations':('alleges','claims','states','disputes'),
    'claim':('claims','alleges','allegation','states'),
    'claims':('claim','alleges','allegation','states'),
    'reason':('because','due','reason','disputes','claims'),
    'court':('tribunal','judge','hearing','order'),
    'hearing':('listed','scheduled','adjourned','court'),
    'settled':('settlement','disposed','judgment','pending'),
    'resolved':('settlement','disposed','judgment','pending'),
}
def clean(text):
    return ' '.join(str(text or '').replace('\x00',' ').split())
def normalized(q):return clean(unicodedata.normalize('NFKC',str(q))).casefold().strip(' .?!')
def words(text):
    # Keep full identifier tokens and numeric groups.
    return re.findall(r'[^\W_]+(?:[-/][^\W_]+)*',unicodedata.normalize('NFKC',str(text)).casefold(),flags=re.UNICODE)
def terms(q):return [t for t in dict.fromkeys(words(q)) if t not in STOP and (len(t)>1 or t.isdigit())]
def expand(tokens):
    out={}
    for t in tokens:
        for alt in ALIASES.get(t,()):out[alt]=.32
    return out
def metadata(rec):
    page=rec.get('page_number') if rec.get('page_number') is not None else rec.get('page')
    para=rec.get('paragraph_number')
    table=rec.get('table_number')
    row=rec.get('row_number')
    ref=rec.get('source_reference')
    if not ref:
        if table is not None and row is not None:ref=f'Table {table}, row {row}'
        elif para is not None:ref=f'Paragraph {para}'
        elif page is not None:ref=f'Page {page}'
        else:ref='Document text'
    return {'filename':str(rec.get('filename') or rec.get('source_filename') or 'Uploaded document'),
            'document_id':rec.get('source_document_id') or rec.get('document_id'),
            'source_document_id':rec.get('source_document_id') or rec.get('document_id'),
            'page_number':page,'page':page,'paragraph_number':para,
            'table_number':table,'row_number':row,'source_reference':str(ref)}
def windows(text,limit=1500,overlap=200):
    if len(text)<=limit:
        if text:yield text
        return
    start=0
    while start<len(text):
        end=min(len(text),start+limit)
        if end<len(text):
            boundary=text.rfind(' ',start+limit//2,end)
            if boundary>start:end=boundary
        value=text[start:end].strip()
        if value:yield value
        if end==len(text):break
        start=max(start+1,end-overlap)

def build_passages(records,case):
    # Use metadata from actual extraction, not model-provided citations.
    if isinstance(records,dict):records=records.get('records') or records.get('pages') or records.get('results') or []
    if not isinstance(records,(tuple,list)):return []
    out=[];seen=set()
    for rec in records:
        if not isinstance(rec,dict):continue
        if rec.get('case_id') and str(rec['case_id'])!=case:continue
        raw=rec.get('lines')
        if isinstance(raw,list):
            text=' '.join(str(x.get('text','') if isinstance(x,dict) else x) for x in raw)
        else:text=''
        text=clean(text) or clean(rec.get('text') or rec.get('excerpt'))
        if not text:continue
        meta=metadata(rec)
        for passage in windows(text):
            key=(meta['filename'],meta['source_reference'],passage)
            if key in seen:continue
            seen.add(key)
            idx=len(out)+1
            out.append({**meta,'case_id':case,'citation_id':f'S{idx}','label':f'S{idx}','text':passage})
    return out

def read_records(case):
    # Use current application's own loader and only the authenticated selection.
    # Never construct paths from the user's text or scan other case files.
    from backend.app.main import get_document_page_records
    case=str(UUID(str(case)))
    return build_passages(get_document_page_records(case),case)

def direct_roles(q):
    return tuple(dict.fromkeys(m.group(1).casefold() for m in ROLE.finditer(q)))
def role_fields(passages,role):
    result=[]
    pat=re.compile(r'(?i)(?:^|\b)'+re.escape(role)+r'\s*[:–-]\s*(.{2,180})')
    for s in passages:
        match=pat.search(s['text'])
        if not match:continue
        # Header fields can be on a flattened PDF page. Stop before the next
        # field label, sentence break, or obvious header.
        value=re.split(r'(?i)\s+(?:'+ '|'.join(ROLES)+r'|case\s+(?:no|number)|date|section|court|background)\s*[:–-]|[;\n]|\.(?=\s+[A-Z])',match.group(1),maxsplit=1)[0].strip(' .|')
        if value and len(value)<=140 and len(value.split())<=24 and not re.search(r'(?i)\b(?:states that|claims that|alleges that|disputes that)\b',value):
            if not any(value.casefold()==v.casefold() for v,_ in result):result.append((value,s))
    return result[:5]

def rank(passages,q,limit=7):
    if not passages:return []
    tokens=terms(q)
    if not tokens:return []
    aliases=expand(tokens)
    ids={m.group(0).casefold() for m in REFERENCE.finditer(q)}
    roles=direct_roles(q)
    counts=[Counter(words(s['text'])) for s in passages]
    lengths=[sum(c.values()) for c in counts]
    avg=max(1,sum(lengths)/len(lengths))
    relevant=set(tokens)|set(aliases)
    df={t:sum(t in c for c in counts) for t in relevant}
    ranked=[]
    for ix,s in enumerate(passages):
        c=counts[ix];score=0;exact=set(tokens)&c.keys()
        for t in relevant:
            tf=c.get(t,0)
            if not tf:continue
            weight=1 if t in tokens else aliases[t]
            if t in ids:weight*=9
            if t in roles:weight*=2
            idf=math.log(1+(len(counts)-df[t]+.5)/(df[t]+.5))
            score+=weight*idf*(tf*2.2)/(tf+1.2*(.25+.75*lengths[ix]/avg))
        for role in roles:
            if re.search(r'(?i)\b'+re.escape(role)+r'\s*[:–-]',s['text']):score+=4
        # An explicit record identifier must match: do not retrieve a different
        # invoice/payment on the strength of a generic word alone.
        if ids and not any(i in c for i in ids):continue
        # Alias-only hits are allowed only alongside a genuinely matching term.
        if not exact or score<=0:continue
        ranked.append((score,ix,s))
    ranked.sort(key=lambda x:(-x[0],x[1]))
    return [s for _,_,s in ranked[:limit]]

def independent(q,mode):
    if mode not in ('auto','document','case',''):return True
    if GREETING.fullmatch(q.strip()):return True
    if EXPLICIT_GENERAL.search(q) and not CASE_CUE.search(q):return True
    # Statutory questions go through the already verified law library, not
    # private-case extraction unless asking specifically about the record.
    if (LAW_REFERENCE.search(q) or GENERAL_LEGAL.search(q)) and not re.search(r'(?i)\b(?:this|that|above|selected|uploaded|my)\s+(?:case|record|document)',q):return True
    return False

def previous_topic(history,is_report):
    for q,data in history:
        if is_report(q):continue
        if data.get('action') in ('case_status','case_evidence') or data.get('sources'):
            effective=data.get('effective_question') or q
            if normalized(effective) and not VAGUE.fullmatch(normalized(effective)):
                return str(effective)[:800]
        # An old failing case question still provides retrieval intent.
        if CASE_CUE.search(q) or REFERENCE.search(q):return str(q)[:800]
        if VAGUE.fullmatch(normalized(q)) and data.get('status')=='clarification_required':continue
        return ''
    return ''

def query_for(q,history,is_report):
    prior=previous_topic(history,is_report)
    if prior and REFERENTIAL.search(q) and not (direct_roles(q) or REFERENCE.search(q)):
        return clean(prior+' '+q)[:1200]
    return clean(q)

def is_case_query(q,mode,passages,history,is_report):
    if independent(q,mode):return False
    if CASE_CUE.search(q) or REFERENCE.search(q) or direct_roles(q):return True
    if REFERENTIAL.search(q) and previous_topic(history,is_report):return True
    if mode in ('document','case'):return True
    return bool(rank(passages,q,limit=1))

def result(answer,sources,case,query,status='retrieved'):
    return {'status':status,'mode':'document','action':'case_evidence','answer':answer,
            'sources':sources,'sections':[],'retained_case_id':case,'effective_question':query}
def short_excerpt(text,limit=480):
    # A quote must actually occur in the source. Cut at word boundary.
    if len(text)<=limit:return text
    i=text.rfind(' ',0,limit)
    return text[:i if i>limit//2 else limit]+'…'

def party_answer(q,query,passages,ranked,case):
    roles=direct_roles(q) or direct_roles(query)
    if not roles:return None
    # Direct party identification or broad "tell about" requests; specific
    # questions about actions/dates/claims should be answered by retrieval.
    qterms=set(terms(q))
    basic=qterms<=set(ROLES)|{'name','names','identity','identify','person','persons','party','parties'} or VAGUE.fullmatch(normalized(q))
    if not basic:return None
    lines=[];chosen=[]
    for role in roles:
        facts=role_fields(passages,role)
        if facts:
            if len(facts)==1:
                v,s=facts[0];lines.append(f'**{role.title()}: {v}.** [{s["citation_id"]}]');chosen.append(s)
            else:
                lines.append(f'**Recorded versions of the {role}:**')
                for v,s in facts:
                    lines.append(f'- {v} [{s["citation_id"]}]');chosen.append(s)
    if not lines:return None
    details=[]
    for s in ranked:
        if s in chosen:continue
        if any(re.search(r'(?i)\b'+re.escape(r)+r'\b',s['text']) for r in roles) and len(s['text'].split())>=9:
            details.append('- '+short_excerpt(s['text'])+' ['+s['citation_id']+']')
            chosen.append(s)
            if len(details)>=3:break
    if details:lines.extend(['','**What the uploaded records say about this party**',*details])
    lines.extend(['','These are statements in the selected records, not independent court findings.'])
    return result('\n'.join(lines),chosen,case,query)

async def answer(q,query,passages,case,*,allow_model=True):
    chosen=rank(passages,query)
    party=party_answer(q,query,passages,chosen,case)
    if party:return party
    if not chosen:
        return result('I could not locate a passage in the selected case that answers this question. The case is still selected; the requested detail may not be in its uploaded documents. Please specify the name, date, record ID, or relevant document.',[],case,query,'not_found')
    # Prefer the existing hybrid RAG + Ollama synthesis only for explanatory
    # requests. Exact field and identifier queries remain source-extractive.
    if allow_model and EXPLAIN.search(q) and not REFERENCE.search(query) and not VAGUE.fullmatch(normalized(q)):
        try:
            from backend.app.services import hybrid_answer as hybrid
            draft=await asyncio.wait_for(hybrid.synthesize(query,{'status':'retrieved','answer':'','sources':chosen}),timeout=30)
            if draft.get('hybrid')=='rag_ollama' and isinstance(draft.get('answer'),str) and draft['answer'].strip():
                out=result(draft['answer'],chosen,case,query,'draft');out['hybrid']='rag_ollama';return out
        except Exception as exc:LOG.info('Case synthesis unavailable: %s',type(exc).__name__)
    lines=['**Relevant information from the selected case**','']
    for s in chosen[:4]:
        lines.append('- '+short_excerpt(s['text'])+' ['+s['citation_id']+']')
    lines.extend(['','These are retrieved passages, not an independent finding. Alleged dates, disputed amounts, and totals must be distinguished from confirmed events.'])
    return result('\n'.join(lines),chosen[:4],case,query)
