"""Bounded, deterministic private evidence ranking; no external inference."""
import math
import re
from collections import Counter
from backend import cloud_case_summary as cs, cloud_hybrid as hybrid

MAX_ROWS = 1600
MAX_SOURCES = 16

# Concept expansion is only a ranking hint, never a source of legal findings.
CONCEPTS = (
    ('payment', 'payments', 'paid', 'pay', 'repayment', 'repaid', 'loan', 'amount', 'receipt', 'invoice', 'outstanding'),
    ('dispute', 'disputed', 'disputes', 'denied', 'denies', 'contested', 'disagreed', 'allegation', 'alleged', 'claim', 'claims'),
    ('hearing', 'hearings', 'listed', 'adjourned', 'proceedings', 'court', 'order', 'trial'),
    ('contract', 'agreement', 'agreed', 'terms', 'obligation'),
    ('petitioner', 'plaintiff', 'claimant', 'applicant', 'complainant'),
    ('respondent', 'defendant', 'accused', 'opposite party'),
    ('evidence', 'receipt', 'exhibit', 'documents', 'records', 'proof', 'annexure'),
    ('status', 'pending', 'disposed', 'judgment', 'settlement', 'award', 'final'),
)

def tokens(value):
    return set(re.findall(r'[^\W_]+', str(value or '').casefold()))

def query_terms(question):
    return cs.terms(question) - {'exactly','exact','really','detailed','more','happens','happened','records','full','complete','all','based','according','ms','mr','mrs','dr','smt','above','section','passage','paragraph'}

def concepts(terms):
    return set().union(*(set(g) for g in CONCEPTS if terms & set(g))) - terms

def unique_rows(rows):
    seen=set()
    for r in rows:
        key=(str(r.get('document_id')),r.get('chunk_no'),r.get('window_start',1))
        if key not in seen and r.get('content'):
            seen.add(key)
            yield r

def stitch_overlapping_rows(rows):
    """Join exact overlapping windows only within one owned document/page.
    The derived source carries the original passage range; never join merely
    adjacent unrelated text or material from different documents.
    """
    groups={}
    for r in rows:
        if r.get('document_id') is None or not isinstance(r.get('chunk_no'),int):
            groups.setdefault(('unassigned',id(r)),[]).append(r)
        else:
            groups.setdefault((str(r['document_id']),r.get('page_no')),[]).append(r)
    result=[]
    for group in groups.values():
        group.sort(key=lambda r:(r.get('chunk_no',0),r.get('window_start',1)))
        current=None;last=None
        for row in group:
            if current is None:
                current=row;last=row;continue
            adjacent=(row.get('chunk_no')==last.get('chunk_no') and row.get('window_start',1)>last.get('window_start',1)) or (row.get('chunk_no')==last.get('chunk_no',0)+1 and row.get('window_start',1)==1)
            a=current['content'].rstrip();b=row['content'].lstrip()
            overlap=next((n for n in range(min(400,len(a),len(b)),44,-1) if a.endswith(b[:n])),0) if adjacent else 0
            if overlap and len(a)+len(b)-overlap<=4200:
                start=current['chunk_no']+1;end=row['chunk_no']+1
                label=(f"Page {row['page_no']}, " if row.get('page_no') else '')+(f"Passages {start}–{end}" if start!=end else f"Passage {start} (combined excerpts)")
                current={**current,'content':a+b[overlap:],'source_reference':label}
            else:
                result.append(current);current=row
            last=row
        if current is not None:result.append(current)
    return result

class PreparedCase:
    """Request-local features, shared across independent topic searches.
    Never persisted or cached across users/cases.
    """
    def __init__(self, rows):
        self.data=[]
        self._statements={}
        self._clean={}
        self._body={}
        self._bm25=None
        for i,r in enumerate(stitch_overlapping_rows(list(unique_rows(rows))[:MAX_ROWS])):
            body=cs.record_text(r['content'])
            if not body.strip():continue
            i=len(self.data)
            self._body[i]=body
            self.data.append((i,r,tokens(body),tokens(r.get('filename')),set(cs.requested_dates(body))))

    def bm25(self):
        if self._bm25 is None:
            self._bm25=hybrid.CandidateBM25([str(r.get("filename") or "")+" "+self._body[i] for i,r,_,_,_ in self.data])
        return self._bm25

    def statements(self,i,r):
        if i not in self._statements:
            statements=cs.sentences(self._body[i])
            self._statements[i]=(statements,[tokens(p) for p in statements])
        return self._statements[i]

    def normalized(self,i,r):
        if i not in self._clean:
            self._clean[i]=cs.clean(self._body[i]).casefold()
        return self._clean[i]


def select_sources(rows, question='', overview=False, limit=MAX_SOURCES, *, prepared=None):
    """Search all bounded case chunks, with IDF, date, sentence and source diversity.
    For precise queries, require actual lexical/date evidence; aliases only boost.
    """
    prepared=prepared if prepared is not None else PreparedCase(rows)
    data=prepared.data
    if not data:return []
    terms=query_terms(question)
    wanted=set(cs.question_dates(question))
    quoted=cs.excerpt_question(question)
    broad=not quoted and (overview or bool(cs.TIMELINE.search(question) or cs.OVERVIEW.search(question)) and not wanted)
    quoted_text=cs.clean(re.sub(r'\bPage\s+\d+\s+of\s+\d+\b',' ',question,flags=re.I)).casefold() if quoted else ''
    expanded=concepts(terms)
    df=Counter(w for _,_,words,names,_ in data for w in terms & (words|names))
    weight={w:1+math.log((1+len(data))/(1+df[w])) for w in terms}
    # Compute candidate BM25 on the already authorized, request-local case.
    # Exact dates, person queries and eligibility remain unchanged.
    bm=prepared.bm25() if not broad and not wanted else None
    ranked=[]
    for i,r,words,names,ds in data:
        hit=terms & words
        title_hit=terms & names
        exact_dates=wanted & ds
        if wanted and not exact_dates and not broad:
            continue
        if not broad and not wanted and not (hit or title_hit):
            continue
        # Generic one-word results lose to passages that cover multiple concepts
        # together. Exact dates outrank all approximate matches.
        statements,statement_tokens=prepared.statements(i,r)
        local=max((len(terms & words) for words in statement_tokens),default=len(hit))
        score=sum(weight[w] for w in hit)+1.5*sum(weight[w] for w in title_hit)
        score+=3*local+0.45*min(5,len(words & expanded))+30*len(exact_dates)
        if bm is not None:score+=min(3,bm.score(i,terms))
        if quoted:
            score+=20*sum(1 for p in statements if cs.clean(p).casefold() in quoted_text)
        if broad:
            if any(cs.opening_statement(p) for p in statements):score+=12
            score+=min(8,len(cs.KEY.findall(prepared._body[i])))+min(5,len(ds))
            if cs.STATUS.search(prepared._body[i]):score+=7
            if cs.parties([r]):score+=7
        ranked.append((score,i,r,words,ds))
    ranked.sort(key=lambda x:(-x[0],x[1]))
    if not ranked:return []
    selected=[];docs=Counter();seen=set();covered=set()
    def add(row):
        _,i,r,words,ds=row
        key=prepared.normalized(i,r)
        if i in seen or key in covered or len(selected)>=limit:return
        selected.append(r);seen.add(i);covered.add(key);docs[str(r.get('document_id'))]+=1
    # Cover the beginning and latest dated material, plus contrasting claims,
    # rather than returning only the first page of every document.
    if wanted:
        for d in sorted(wanted):
            match=next((x for x in ranked if d in x[4]),None)
            if match:add(match)
    if broad:
        # Include the introduction and ending of the most relevant documents,
        # rather than only passages that repeat the word "court" or "claim".
        for doc in list(dict.fromkeys(str(x[2].get('document_id')) for x in ranked))[:4]:
            group=[x for x in ranked if str(x[2].get('document_id'))==doc]
            order=lambda x:(x[2].get('page_no') or 0,x[2].get('chunk_no') or 0,x[2].get('window_start') or 1)
            ordered=sorted(group,key=order)
            add(ordered[0])
            add(ordered[-1])
            # Formal judgments often split the opening facts and operative
            # order at page boundaries. Reserve both adjacent passages.
            from backend.cloud_judgment_digest import formal_header
            if len(ordered)>1 and formal_header(ordered[0][2].get('content','')):
                add(ordered[1])
                add(ordered[-2])
        opening=next((x for x in ranked if any(cs.opening_statement(p) for p in prepared.statements(x[1],x[2])[0])),None)
        if opening:add(opening)
        dated=[x for x in ranked if x[4]]
        if dated:
            add(min(dated,key=lambda x:min(x[4])))
            add(max(dated,key=lambda x:max(x[4])))
        for pat in (cs.STATUS,cs.DISPUTE,cs.MONEY,cs.PROCEDURE,cs.POSITION):
            match=next((x for x in ranked if pat.search(prepared._body[x[1]])),None)
            if match:add(match)
        for x in ranked:
            if docs[str(x[2].get('document_id'))]==0:add(x)
            if len(selected)>=min(limit,10):break
    # Diversity penalty prevents repetitive adjacent passages from dominating.
    while len(selected)<limit:
        choices=[x for x in ranked if x[1] not in seen and prepared.normalized(x[1],x[2]) not in covered]
        if not choices:break
        best=max(choices,key=lambda x:(x[0]-2*docs[str(x[2].get('document_id'))],-x[1]))
        add(best)
    return selected

def owned_case_records(c,uid,case_id):
    """Caller must have revalidated the active session. Scope both tables and
    explicitly exclude any pending deletion and non-indexed documents."""
    from fastapi import HTTPException
    c.execute('SELECT 1 AS ok FROM jc_cloud.cases WHERE owner_id=%s AND id=%s',(uid,case_id))
    if not c.fetchone():raise HTTPException(404,'Case not found')
    c.execute("""SELECT d.id::text AS document_id,d.filename,p.chunk_no,p.page_no,
        substring(p.content from w.pos for 3000) AS content,w.pos AS window_start
        FROM jc_cloud.documents d JOIN jc_cloud.document_chunks p
        ON p.owner_id=d.owner_id AND p.document_id=d.id
        CROSS JOIN LATERAL generate_series(1,char_length(p.content),2600) AS w(pos)
        WHERE d.owner_id=%s AND d.case_id=%s AND NOT d.deletion_pending
        AND d.index_status IN ('ready','partial')
        ORDER BY p.chunk_no,d.created_at,d.id,w.pos LIMIT %s""",(uid,case_id,MAX_ROWS))
    return [{**dict(r),'source_kind':'private_case',
             'source_reference':(f"Page {r['page_no']}, " if r['page_no'] else '')+f"Passage {r['chunk_no']+1}"+(f" · excerpt offset {r['window_start']}" if r.get('window_start',1)>1 else '')}
            for r in c.fetchall()]

def coverage(c,uid,case_id):
    c.execute("""SELECT d.id::text AS document_id,filename,index_status,count(p.chunk_no)::int AS chunks
        FROM jc_cloud.documents d LEFT JOIN jc_cloud.document_chunks p
          ON p.owner_id=d.owner_id AND p.document_id=d.id
        WHERE d.owner_id=%s AND d.case_id=%s AND NOT d.deletion_pending
        GROUP BY d.id,d.filename,d.index_status ORDER BY d.filename,d.id""",(uid,case_id))
    return [dict(r) for r in c.fetchall()]

