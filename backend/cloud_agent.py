"""Bounded research agent: observe evidence, choose tools, re-retrieve, verify.

Private decisions run entirely in the backend; the hosted controller can only
choose enumerated, read-only searches of the owner-approved public library.
No model-generated SQL, URLs, private queries or unbounded loops.
"""
import re
import logging
import time
from backend import cloud_shared as shared, cloud_quality as quality
from backend import cloud_case_summary as cs, cloud_catalog as catalog

LOG=logging.getLogger("uvicorn.error")
MAX_ACTIONS=2
MAX_RESEARCH_SECONDS=12
MAX_PUBLIC_SOURCES=8
MAX_PRIVATE_SOURCES=16
MAX_TOPICS=6
# A deliberately small set of equivalent search phrases. These are retrieval
# hints, not new facts or assumptions about who did what.
ALIASES=(
    (r'\brepayment\b','repay repaid'),
    (r'\bdeliver(?:y|ed)\b','delivery delivered'),
    (r'\brefund(?:ed)?\b','refund refunded'),
    (r'\bcommission(?:ing|ed)\b','commissioning commissioned'),
    (r'\binstall(?:ation|ed)\b','installation installed'),
    (r'\baccept(?:ance|ed)\b','acceptance accepted'),
    (r'\btermination\b','terminated termination'),
    (r'\breceipt\b','received receipt'),
)

# A list pasted into a chat composer may lose its first bullet, or all
# line breaks. Only split implicit lists at a new independent instruction.
TASK_START=r"(?:please\s+)?(?:what|which|who|why|when|where|how|explain|define|describe|tell me|compare|summari[sz]e|list|identify|analy[sz]e|review|prepare|show|give me|calculate)\b"

def explicit_topics(question):
    """Recognize explicit and flattened lists of independent questions.
    Preserve an unmarked first question, dates, ordinary hyphens, and
    comparisons within one question. Do not split pasted document prose.
    """
    q=str(question or '').strip()
    q=re.sub(r'\\(?=[-*])','',q)
    if re.match(r'(?:[-*•]\s+|\d{1,2}[.)]\s+)',q):
        # Explicit list markers at line boundaries or flattened dash bullets.
        parts=re.split(r'(?:^|\s+)[-*•]\s+|(?:^|\n)\s*\d{1,2}[.)]\s+',q)
    elif re.match(TASK_START,q,re.I):
        # Detect an unmarked first question and subsequent task markers.
        # A hyphen within a phrase or a statute comparison is not a boundary.
        boundary=(r'(?:\s+[-*•]\s+|\n+\s*|;\s*|(?<=[?.!])\s+)'
                  r'(?='+TASK_START+r')')
        parts=re.split(boundary,q,flags=re.I)
    else:return []
    parts=[p.strip() for p in parts if p.strip()]
    return parts if len(parts)>1 else []

def split_topics(question):
    explicit=explicit_topics(question)
    if explicit:
        # Maintain the existing public-retrieval decomposition of conjoined
        # questions in unmarked prose. Mixed task planning keeps each listed
        # item intact (e.g. weaknesses AND missing evidence).
        if not re.search(r'(?:^|\s)[-*•]\s+|(?:^|\n)\s*\d{1,2}[.)]\s+',question):
            explicit=[item.strip() for part in explicit for item in re.split(r'\s+and\s+(?='+TASK_START+r')',part,flags=re.I) if item.strip()]
        return explicit[:MAX_TOPICS]
    parts=re.split(r'(?<=\?)\s+|(?:\n+\s*|;\s*|\s+and\s+)(?=(?:[-*]\s+|\d+[.)]\s+)?(?:what|which|who|why|when|where|how|explain|define|describe|tell me|compare|summari[sz]e)\b)',question,flags=re.I)
    return list(dict.fromkeys(p.strip() for p in parts if p.strip()))[:MAX_TOPICS] or [question]

def key(row,private=False):
    if private:
        return (str(row.get('document_id')),row.get('chunk_no'),row.get('window_start',1),row.get('source_reference'))
    return (str(row.get('source_id')),row.get('chunk_no'),row.get('source_reference'))

def interleave(groups,limit,private=False):
    out=[];seen=set()
    for rank in range(max(map(len,groups),default=0)):
        for group in groups:
            if rank>=len(group):continue
            row=group[rank];k=key(row,private)
            if k in seen:continue
            seen.add(k);out.append(row)
            if len(out)>=limit:return out
    return out

def private_sources(rows,question,overview=False):
    """Use the verified owner/case rows already loaded by the caller."""
    if overview or cs.OVERVIEW.search(question) or cs.TIMELINE.search(question) or cs.excerpt_question(question):
        return quality.select_sources(rows,question,overview=overview)
    topics=split_topics(question)
    groups=[]
    prepared=quality.PreparedCase(rows)
    for topic in topics:
        found=quality.select_sources(rows,topic,limit=MAX_PRIVATE_SOURCES,prepared=prepared)
        # Retry only a missing topical match, never replace an exact date,
        # person or numbered legal provision with a vague synonym search.
        if not found and not re.search(r'\d',topic) and not cs.who_question(topic):
            aliases=[extra for pattern,extra in ALIASES if re.search(pattern,topic,re.I)]
            if aliases:
                found=quality.select_sources(rows,topic+' '+' '.join(aliases[:2]),limit=6,prepared=prepared)
        groups.append(found)
    return interleave(groups,MAX_PRIVATE_SOURCES,True)

def private_answer(question,sources,focus):
    topics=split_topics(focus or question)
    if len(topics)==1 or cs.excerpt_question(focus or question) or cs.OVERVIEW.search(focus or question) or cs.TIMELINE.search(focus or question):
        return cs.summarize(question,sources,focus)
    # Independent questions should not compete for one generic summary.
    # Keep global citation indexes; the summarizer receives only the same
    # authorized evidence, and its date/person checks are unchanged.
    return '\n\n'.join('## '+cs.safe_md(topic)+'\n\n'+cs.summarize(topic,sources,topic) for topic in topics)

def approved(row):
    return row.get('source_kind') in ('public_law','public_judgment') and shared.official(row.get('source_url')) and bool(row.get('content'))

def covered(topic,sources):
    terms=set(shared.words(topic))
    if not terms:return bool(sources)
    required=max(1,(len(terms)*2+2)//3)
    return any(len(terms & quality.tokens(str(s.get('filename',''))+' '+str(s.get('content',''))))>=required for s in sources if approved(s))

def public_options(question,sources):
    """Build a constrained tool menu for weakly covered or complex topics.
    Never loosen an explicitly named article, Act/section, or case identity."""
    groups=[];seen=set()
    topics=split_topics(question)
    deep=len(topics)>1 or bool(re.search(r"\b(?:compare|analyse|analyze|analysis|detailed|in detail|research|precedents?|case law)\b",question,re.I))
    for topic in topics:
        options=[]
        if not shared.is_legal(topic):continue
        if shared.exact_ref(topic) is not None or shared.topic(topic) or shared.overview_act(topic) or shared.NAMED_JUDGMENT.search(topic):continue
        if covered(topic,sources) and not deep:continue
        terms=shared.words(topic)
        if not terms:continue
        wants_judgments=bool(re.search(r'\b(?:judgments?|precedents?|case law|court decisions?)\b',topic,re.I))
        modes=['judgment'] if wants_judgments else ['law','judgment']
        for mode in modes:
            q=topic[:500].strip()
            k=(q.casefold(),mode)
            if k not in seen:seen.add(k);options.append({'query':q,'mode':mode,'topic':topic})
        # Relax only filler/extra terms from the user's original question,
        # not a specific named statute or number. No model-supplied queries.
        if len(terms)>3 and not shared.act_names(topic) and not re.search(r'\d',topic):
            q=' '.join(terms[:3]);mode='judgment' if wants_judgments else 'law'
            k=(q.casefold(),mode)
            if k not in seen:seen.add(k);options.append({'query':q,'mode':mode,'topic':topic})
        groups.append(options)
    return [group[i] for i in range(max(map(len,groups),default=0)) for group in groups if i<len(group)][:8]

def refine_public(question,sources,choose,search,trace=None):
    """Observe evidence, select allowlisted actions, execute and reassess.
    One model decision, at most two searches. A successful search can make a
    same-topic/same-kind second action redundant. Retain original citations.
    """
    started=time.monotonic()
    info={'planner':0,'selected':0,'executed':0,'novel':0,'stop':'not_needed'}
    def finish(result):
        info['elapsed_ms']=round((time.monotonic()-started)*1000)
        if trace is not None:trace.update(info)
        if info['planner']:
            LOG.info('Agentic RAG: planner=%d selected=%d executed=%d novel=%d stop=%s elapsed_ms=%d',
                     info['planner'],info['selected'],info['executed'],info['novel'],info['stop'],info['elapsed_ms'])
        return result
    if any(not approved(s) for s in sources):
        info['stop']='blocked';return finish(sources)
    options=public_options(question,sources)
    if not options:return finish(sources)
    info['planner']=1
    ids=choose(question,sources,options)
    valid=[]
    if isinstance(ids,(list,tuple)):
        for i in ids:
            if type(i) is int and 1<=i<=len(options) and i not in valid:valid.append(i)
            if len(valid)==MAX_ACTIONS:break
    info['selected']=len(valid)
    if not valid:
        info['stop']='planner_stop';return finish(sources)
    groups=[];seen={key(s) for s in sources};satisfied=set()
    for i in valid:
        if time.monotonic()-started>=MAX_RESEARCH_SECONDS:
            info['stop']='time_budget';break
        tool=options[i-1]
        identity=(tool['topic'],tool['mode'])
        # Evaluate the newly retrieved evidence, not just the original plan.
        # Never skip a different topic or a different evidence type.
        if identity in satisfied:
            info['stop']='evidence_sufficient';continue
        found=[]
        info['executed']+=1
        try:
            rows=search(tool['query'],tool['mode'])
        except Exception as exc:
            LOG.warning('Optional public research search failed: %s',type(exc).__name__)
            info['stop']='search_failed';continue
        for row in rows:
            if not approved(row) or key(row) in seen:continue
            if not covered(tool['query'],[row]):continue
            seen.add(key(row));found.append(row)
            if len(found)>=2:break
        groups.append(found)
        if found and covered(tool['topic'],found):satisfied.add(identity)
        # The first observation can show a search failed to fill the gap.
        # A single alternate allowlisted action is permitted for that topic
        # even when the planner initially selected only one search.
        if not found and len(valid)==1 and not covered(tool['topic'],sources):
            alternate=next((j for j,opt in enumerate(options,1)
                            if j!=i and opt['topic']==tool['topic'] and opt['mode']!=tool['mode']),None)
            if alternate is not None:valid.append(alternate)
    new=interleave(groups,4)
    info['novel']=len(new)
    if info['stop']=='not_needed':info['stop']='completed' if new else 'no_novel_evidence'
    if not new:return finish(sources)
    # Preserve at least the first four original sources, and keep statutory
    # provisions and distinct evidence types ahead of lower-ranked duplicates.
    return finish(list(sources)[:MAX_PUBLIC_SOURCES-len(new)]+new)

def primary_citation_missing(question,answer,sources):
    """A cited repeal/other source cannot substitute for the requested rule.
    This is a narrow citation-coverage check, not factual/legal verification."""
    ref=shared.exact_ref(question)
    if not isinstance(ref,tuple):return False
    act,num=ref;label=catalog.label(act)
    pattern=r'^'+re.escape(label)+r'\s+'+re.escape(num)+r'(?![A-Za-z0-9])'
    primary={i for i,s in enumerate(sources,1) if s.get('source_kind')=='public_law' and act in shared.act_names(s.get('filename','')) and re.search(pattern,str(s.get('source_reference','')),re.I)}
    if not primary:return False
    cited={int(x) for x in re.findall(r'\[S(\d{1,3})\]',answer)}
    return not bool(primary & cited)
