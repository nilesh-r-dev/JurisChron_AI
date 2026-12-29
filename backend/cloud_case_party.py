"""Resolve a user-stated case reference to an explicitly identified party.

Names are references, not identity verification. Never derive a party role
from occurrence counts, a surname, a cited precedent, or the account profile.
"""
import re
from dataclasses import dataclass
from backend import cloud_case_summary as cs, cloud_judgment_digest as jd

ROLES=r'plaintiff|petitioner|claimant|complainant|appellant|defendant|respondent|accused|opposite party'
WORD=r"[^\W\d_]+(?:[.'’\-][^\W\d_]+)*\.?"
NAME=r"(?P<name>"+WORD+r"(?:[ \t]+"+WORD+r"){1,8}?)"
PREFIX=re.compile(r"^\s*(?P<relation>my name is|my company is|our company is|i am from|i am|i['’]m|i represent|i act for|my client is)\s+(?:Mr\.?\s+|Mrs\.?\s+|Ms\.?\s+|Dr\.?\s+)?"+NAME+r"(?=\s*(?:[,;:!?]|\.(?:\s|$)|$)|\s+(?:so|and|please|tell|where|what|which|how|can|could|should|will)\b)",re.I)
SUFFIX=re.compile(r"^\s*(?:Mr\.?\s+|Mrs\.?\s+|Ms\.?\s+|Dr\.?\s+)?"+NAME+r"\s+(?P<relation>this is (?:an? )?me|is me|is my name|is my client|this is my client|(?:this is |is )(?:my|our) company|(?:this is |is )my firm)\b",re.I)
NON_NAME=re.compile(r"\b(?:the|a|an|not|my|your|their|this|that|me|you|he|she|it|we|they|is|am|are|be|in|on|at|of|to|for|from|so|and|please|tell|where|what|which|how|can|could|should|will|need|want|case|lawyer|advocate|student|client|party|estate|legal|representative|plaintiff|petitioner|claimant|complainant|appellant|defendant|respondent|accused|opposite|witness|judge|here|today|happy|sad|fine)\b",re.I)

@dataclass(frozen=True)
class Reference:
    name:str
    relation:str

@dataclass(frozen=True)
class Match:
    state:str
    role:str|None=None
    refs:tuple=()
    statement:str=''

def stated_reference(question):
    """Recognize self/client identification, not mentions or 'who is' queries."""
    if not question or cs.excerpt_question(question):return None
    # Non-greedy tokenization at explicit delimiters: the regex's greedy name
    # can otherwise consume "so tell me" before reaching a later punctuation.
    q=str(question).strip()
    m=SUFFIX.match(q)
    if not m:
        # Truncate only the question following a self-identification phrase.
        q=re.split(r'\s+(?:so|and|please|tell|where|what|which|how|can|could|should|will)\b',q,maxsplit=1,flags=re.I)[0]
        m=PREFIX.match(q)
    if not m:return None
    name=re.sub(r'\s+',' ',m.group('name')).rstrip('.').strip()
    if not name or len(name)>100 or NON_NAME.search(name):return None
    rel=m.group('relation').lower()
    if rel in ('i am',"i'm",'i’m') and not all(w[0].isupper() for w in name.split()):
        # A lowercase "I am very tired" is not a name. Explicit "my name is"
        # and "NAME this is me" remain case insensitive.
        return None
    return Reference(name,'client' if any(word in rel for word in ('client','represent','act for','company','firm','from')) else 'self')

def _name_rx(name):
    # Whole, exact name; allow whitespace line wraps, not partial/surname matches.
    words=name.split()
    # Allow only explicitly equivalent company legal suffixes. Never match
    # solely on a trade name, shortened initials, or a partial party name.
    if len(words)>=4 and words[-2].rstrip('.').lower() in ('private','pvt') and words[-1].rstrip('.').lower() in ('limited','ltd'):
        return r'(?<!\w)'+r'\s+'.join(re.escape(w) for w in words[:-2])+r'\s+(?:private|pvt\.?)\s+(?:limited|ltd\.?)(?!\w)'
    return r'(?<!\w)'+r'\s+'.join(re.escape(w) for w in words)+r'(?!\w)'

def _side(role):
    return 'claimant' if role in ('plaintiff','petitioner','claimant','complainant','appellant') else 'responding'

def identify(reference,facts,scope,rows):
    if not reference:return Match('none')
    if scope not in ('primary','judgment'):return Match('unresolved')
    name=_name_rx(reference.name)
    death=re.compile(r'\b(?:late|deceased)\s+(?:(?:Mr|Mrs|Ms|Dr|Shri|Smt)\.?\s+)?'+name+r'|'+name+r'\s*(?:\(\s*deceased\s*\)|,?\s+(?:has |had )?(?:died|passed away|is deceased|was deceased)\b)',re.I)
    # Named person must follow a party label immediately, or be introduced by
    # name followed by an unambiguous role. Avoid e.g. "plaintiff denied Name".
    title=r'(?:(?:Mr|Mrs|Ms|Dr|Shri|Smt)\.?\s+)?'
    before=re.compile(r'(?:^|[\s;,(])(?P<role>'+ROLES+r')\s*[:\-]?\s+'+title+name+r'(?!\s*\x27s\b|\s*’s\b)(?=\s*(?:[,;:.()\n]|$)|\s+(?:filed|claims?|alleges?|disputes?|denies|contends?|states?|asserts?|seeks?|submitted|represented|was|is|has|had|and\s+(?:the\s+)?(?:defendant|respondent|plaintiff|petitioner))\b)',re.I)
    after=re.compile(name+r'\s*(?:,\s*|\(\s*|\s+(?:is|was)\s+)(?:the\s+|a\s+)?(?P<role>'+ROLES+r')\b(?![\w\'’]|\s+(?:father|mother|son|daughter|brother|sister|wife|husband|counsel|advocate|lawyer|representative)\b)',re.I)
    occurrences=[]; deceased=[]; parties=[]
    for fact,ids in facts:
        if not re.search(name,fact,re.I):continue
        occurrences.append((fact,ids))
        if death.search(fact):deceased.append((fact,ids))
        for pattern in (before,after):
            m=pattern.search(fact)
            if m:parties.append((m.group('role').lower(),ids,fact))
    if scope=='judgment':
        # Only the opening formal caption of the one current judgment. Never
        # scan citations or a different uploaded judgment for a party role.
        allowed={i for _,ids in facts for i in ids}
        caption=re.compile(r'^\s*'+title+name+r'(?:\s*(?:&|AND)\s*(?:ORS?\.?|OTHERS?))?\s*(?:[.…·:_\-]{2,}|…)\s*(?P<role>'+ROLES+r')(?:\(S\)|S)?\b',re.I|re.M)
        for i,row in enumerate(rows,1):
            if i not in allowed or not jd.formal_header(row.get('content','')):continue
            header=re.split(r'\bJ\s*U\s*D\s*G\s*M\s*E\s*N\s*T\b',row['content'][:2400],maxsplit=1,flags=re.I)[0]
            m=caption.search(header)
            if m:parties.append((m.group('role').lower(),(i,),m.group(0).strip()))
    if deceased:
        f,ids=deceased[0]
        return Match('deceased',refs=ids,statement=f)
    if len({_side(role) for role,_,_ in parties})>1:
        return Match('ambiguous',refs=parties[0][1],statement=parties[0][2])
    if parties:
        # Prefer an explicit current-case narrative over a caption label.
        role,ids,statement=max(parties,key=lambda p:bool(re.search(r'\b'+re.escape(p[0])+r'\s*:\s*'+name,p[2],re.I)))
        return Match('matched',role,ids,statement)
    if occurrences:
        f,ids=occurrences[0]
        return Match('mentioned',refs=ids,statement=f)
    return Match('unresolved')


def caption_parties(facts,scope,rows):
    """Return explicit party labels from the current formal caption only."""
    if scope!='judgment':return []
    allowed={i for _,ids in facts for i in ids}
    pattern=re.compile(r'^\s*(?P<name>[^\n]{2,100}?)\s*(?:[.…·:_\-]{2,}|…)\s*(?P<role>'+ROLES+r')(?:\(S\)|S)?\s*$',re.I|re.M)
    result=[]
    for i,row in enumerate(rows,1):
        if i not in allowed or not jd.formal_header(row.get('content','')):continue
        header=re.split(r'\bJ\s*U\s*D\s*G\s*M\s*E\s*N\s*T\b',row['content'][:2400],maxsplit=1,flags=re.I)[0]
        for m in pattern.finditer(header):
            name=m.group('name').strip()
            if name and not re.search(r'\d|\b(?:court|jurisdiction|appeal no|versus)\b',name,re.I):
                result.append((name,m.group('role').lower(),(i,)))
    return result[:4]
