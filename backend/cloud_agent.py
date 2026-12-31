"""Bounded research agent: observe evidence, choose tools, re-retrieve, verify.

Private decisions run entirely in the backend; the hosted controller can only
choose enumerated, read-only searches of the owner-approved public library.
No model-generated SQL, URLs, private queries or unbounded loops.
"""
import re
from backend import cloud_shared as shared, cloud_quality as quality
from backend import cloud_case_summary as cs, cloud_catalog as catalog

MAX_ACTIONS=2
MAX_PUBLIC_SOURCES=8
MAX_PRIVATE_SOURCES=16
MAX_TOPICS=4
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

def split_topics(question):
    parts=re.split(r'(?<=\?)\s+|(?:\n+\s*|;\s*|\s+and\s+)(?=(?:[-*]\s+|\d+[.)]\s+)?(?:what|which|who|why|when|where|how|explain|define|describe|tell me)\b)',question,flags=re.I)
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
    for topic in topics:
        found=quality.select_sources(rows,topic,limit=MAX_PRIVATE_SOURCES)
        # Retry only a missing topical match, never replace an exact date,
        # person or numbered legal provision with a vague synonym search.
        if not found and not re.search(r'\d',topic) and not cs.who_question(topic):
            aliases=[extra for pattern,extra in ALIASES if re.search(pattern,topic,re.I)]
            if aliases:
                found=quality.select_sources(rows,topic+' '+' '.join(aliases[:2]),limit=6)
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
    required=min(2,len(terms))
    return any(len(terms & quality.tokens(str(s.get('filename',''))+' '+str(s.get('content',''))))>=required for s in sources if approved(s))

def public_options(question,sources):
    """Build a constrained tool menu for weakly covered or complex topics.
    Never loosen an explicitly named article, Act/section, or case identity."""
    options=[];seen=set()
    topics=split_topics(question)
    deep=len(topics)>1 or bool(re.search(r"\b(?:compare|analyse|analyze|analysis|detailed|in detail|research|precedents?|case law)\b",question,re.I))
    for topic in topics:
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
            if k not in seen:seen.add(k);options.append({'query':q,'mode':mode})
        # Relax only filler/extra terms from the user's original question,
        # not a specific named statute or number. No model-supplied queries.
        if len(terms)>3 and not shared.act_names(topic) and not re.search(r'\d',topic):
            q=' '.join(terms[:3]);mode='judgment' if wants_judgments else 'law'
            k=(q.casefold(),mode)
            if k not in seen:seen.add(k);options.append({'query':q,'mode':mode})
    return options[:8]

def refine_public(question,sources,choose,search):
    """The model selects tool IDs, not arguments. Observe only approved results.
    At most one planning turn and two extra retrieval calls."""
    if any(not approved(s) for s in sources):return sources
    options=public_options(question,sources)
    if not options:return sources
    ids=choose(question,sources,options)
    if not isinstance(ids,(list,tuple)):return sources
    valid=[]
    for i in ids:
        if type(i) is int and 1<=i<=len(options) and i not in valid:valid.append(i)
        if len(valid)==MAX_ACTIONS:break
    if not valid:return sources
    groups=[];seen={key(s) for s in sources}
    for i in valid:
        tool=options[i-1]
        found=[]
        for row in search(tool['query'],tool['mode']):
            if not approved(row) or key(row) in seen:continue
            if not covered(tool['query'],[row]):continue
            seen.add(key(row));found.append(row)
            if len(found)>=2:break
        groups.append(found)
    new=interleave(groups,4)
    if not new:return sources
    # Keep first-pass evidence first, but reserve room for newly retrieved
    # evidence. The final model receives the resulting citation order only.
    return list(sources)[:MAX_PUBLIC_SOURCES-len(new)]+new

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
