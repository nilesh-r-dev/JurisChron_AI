"""Private, extractive case answers. Never calls a model, network service or DB.
Answers use complete source statements and conservative, meaning-preserving wording.
"""
from datetime import date
import re

MONTHS = dict(zip("january february march april may june july august september october november december".split(), range(1, 13)))
MONTH_PATTERN = '|'.join(MONTHS) + '|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec'
DATE_RE = re.compile(r'(?<!\d)(\d{1,2})[\s./-]+(' + MONTH_PATTERN + r')[\s,./-]+((?:19|20)\d{2})(?!\d)', re.I)
NUM_DATE_RE = re.compile(r'(?<!\d)(\d{1,2})[./-](\d{1,2})[./-]((?:19|20)\d{2})(?!\d)')
ISO_RE = re.compile(r'(?<!\d)((?:19|20)\d{2})-(\d{2})-(\d{2})(?!\d)')
OVERVIEW = re.compile(r'\b(?:summa(?:rize|rise|ry)|overview|what happened|what is this case|explain (?:the |this |above )?(?:judgment|decision|facts of the case)|case details|case position|case status|final (?:judgment|decision|verdict|order|outcome|ruling)|what (?:did the court decide|was the (?:decision|judgment|outcome|ruling|result))|who won|explain (?:this|my|the) case)\b',re.I)
TIMELINE = re.compile(r'\b(?:timeline|chronology|chronological|sequence of events|dates of events)\b',re.I)
SIMPLE = re.compile(r"\b(?:simple (?:way|words|language)|simpler|simplify|easy (?:way|words|language)|can't understand|cannot understand|cant understand|don't understand|dont understand)\b",re.I)
FOLLOWUP = re.compile(r"^\s*(?:(?:i\s+)?(?:can'?t|cannot|don'?t|do not)\s+understand(?:[, .]|\s)+)?(?:please\s+)?(?:explain|tell me|make|summarize|summarise|simplify|describe)?\s*(?:it|that|this|the above|above|the previous answer|previous answer|more)?\s*(?:in\s+)?(?:more\s+)?(?:simple(?:r)?(?:\s+(?:way|words|language))?|easy(?:\s+(?:way|words|language))?|again|more|further|in detail|detail)?[.!?\s]*$",re.I)
STOP=set("a an the and or is are was were this that these those it its in of for to on at by with as from my case document documents what which who when why how explain tell please happened happen day date timeline chronology generate make create simple words way language understand summary summarize summarise overview about information details detail give me can could should there did does do not".split())
KEY = re.compile(r'\b(?:disput\w*|alleg\w*|claim\w*|pending|hearing|settlement|finding|award|invoice|payment|contract|agreement|inspect\w*|deliver\w*|trial|acceptance|evidence|petition\w*|respondents?|order|judgment|filed|amount|loss|liability|Rs\.?|INR)\b',re.I)
ORDER_RESULT = re.compile(r'\b(?:appeal|petition|suit|application) (?:is |stands )(?:accordingly |hereby )?(?:allowed|dismissed|disposed of)|\b(?:we|this court) (?:accordingly )?(?:allow|dismiss|set aside)\b',re.I)
STATUS = re.compile(r'\b(?:remains pending|case is pending|next hearing|no final (?:finding|order|judgment)|no signed settlement|no final finding|no final acceptance|not an award|no final conclusion|case remains|current status\s*:\s*pending|final judgment\s*:\s*not included|last recorded court proceeding)\b',re.I)
DISPUTE = re.compile(r"\b(?:disput\w*|deni\w*|contest\w*|contradict\w*|alleg\w*|opposes?|reject\w*)\b",re.I)
MONEY = re.compile(r"(?:₹|\bINR\b|\bRs\.?\s*\d|\b(?:amount\s+(?:due|paid|claimed|payable|outstanding|of money)|loan|payments?|invoice|compensation|damages|refund|interest\s+(?:rate|on (?:the )?(?:loan|amount|payment)))\b)",re.I)
PROCEDURE = re.compile(r"\b(?:hearing|petition filed|filed|order|adjourn\w*|proceedings|listed|directions?|trial|judgment|(?:appeal|petition|suit|application) (?:is |stands )(?:accordingly |hereby )?(?:allowed|dismissed|disposed of)|set aside)\b",re.I)
POSITION = re.compile(r"\b(?:petitioners?|respondents?|plaintiffs?|defendants?|appellants?|claimants?|applicants?|complainants?)\b",re.I)
ISSUE = re.compile(r"\b(?:subject|disput\w*|breach|claim\w*|alleg\w*|contend\w*|issue|relief|contract|agreement|ownership|inheritance|property|declaration|DNA test)\b",re.I)
EVIDENCE = re.compile(r"\b(?:receipt|exhibit|annexure|invoice|bank transaction|written reply|email|letter|documentary evidence|affidavit|inspection report|registered will|will dated|DNA test|DNA report|expert report)\b",re.I)

SENTENCE = re.compile(r'(?<!Pvt\.)(?<!Ltd\.)(?<!Mr\.)(?<!Mrs\.)(?<!Ms\.)(?<!Smt\.)(?<!Dr\.)(?<!Sr\.)(?<!No\.)(?<!Nos\.)(?<!vs\.)(?<!v\.)(?<!Hon\.)(?<!\b[A-Z]\.)(?<!No\.)(?<!Rs\.)(?<=[.!?])\s+(?=[A-Z0-9])')

def clean(text):
    return re.sub(r'\s+', ' ', str(text or '')).strip()

def dates(text):
    results=[]
    for kind, pattern in [('named',DATE_RE),('numeric',NUM_DATE_RE),('iso',ISO_RE)]:
        for m in pattern.finditer(text):
            try:
                if kind=='named':
                    day, mo, year=m.groups()
                    month=next(v for k,v in MONTHS.items() if k.startswith(mo.lower()[:3]))
                elif kind=='numeric':
                    day, month, year=m.groups()
                else:
                    year, month, day=m.groups()
                d=date(int(year),int(month),int(day))
            except (ValueError,StopIteration):
                continue
            results.append((m.start(),m.end(),d))
    return sorted(results,key=lambda x:x[0])

def requested_dates(question):
    return tuple(dict.fromkeys(x[2] for x in dates(question)))

def is_followup(question):
    q=clean(question)
    return bool(q and (re.fullmatch(r'(?:what|what\s+does\s+this\s+mean|what\s+do\s+you\s+mean|explain\s+(?:this|that|the above)\s+(?:section|paragraph|passage|answer))?[?! .]*',q,re.I) or FOLLOWUP.fullmatch(q) or re.fullmatch(r'(?:why|how|why is that|(?:please )?(?:explain|describe|tell me) (?:in (?:more )?detail(?:s)?|clearly|exactly)(?: what happen(?:ed|s)?(?: exact(?:ly)?)?)?|(?:please )?(?:explain|tell me|describe) what (?:exactly )?happen(?:ed|s)?(?: (?:exact(?:ly)?|in detail|on that day))?|what exactly happen(?:ed|s)?|what happen(?:ed|s)?(?: on that day| exactly)|what does (?:that|it|this) mean|explain more|tell me more|more details|i (?:can\x27t|cannot|cant|don\x27t|dont) understand)[?! .]*',q,re.I)))

def focus(question,history):
    """Reuse an independently meaningful earlier question on a pure follow-up."""
    if is_followup(question):
        for old in reversed(history):
            q=clean(old.get('question'))
            if q and not is_followup(q):
                return q
    return question

def terms(text):
    return set(x for x in re.findall(r"[^\W_]+",text.casefold()) if len(x)>1 and x not in STOP)

def trim(text, size=310):
    text=clean(text).strip(' :;')
    if len(text)<=size:return text
    clipped=text[:size].rsplit(' ',1)[0] or text[:size]
    return clipped.rstrip(' ,;:')+'…'

def safe_md(text):
    # Escape source markup, including pretend citation labels, not our own [S#].
    return re.sub(r'([\\`*_\[\]<>])',r'\\\1',text)

def format_piece(text, i, size=310):
    return safe_md(trim(text,size))+f' [S{i}]'

# PDF extraction wraps sentences at arbitrary horizontal line breaks. Strip
# page furniture, preserve explicit paragraphs/fields/dates, then split sentences.
PAGE_FURNITURE = re.compile(r'^\s*(?:page\s+\d+(?:\s+of\s+\d+)?|\d+\s*/\s*\d+)\s*$',re.I)
FIELD = re.compile(r'^(?:subject|issue|background|petitioner|respondent|plaintiff|defendant|appellant|claimant|applicant|complainant|registered office|represented by|email|contract reference|contract value|recorded payments|calculated original balance|later principal amount claimed|additional damages claimed|total later demand|main dispute|last recorded court proceeding|current status|final judgment|case (?:no\.?|number)|court|date|amount|description|invoice\s*(?:no\.?|number)|total|evidence)\s*:',re.I)
PARA = re.compile(r'^(?:Paragraph\s+\d+\s*|\d{1,3}[.)]\s+(?=[A-Z]))',re.I)
DATE_LABEL = re.compile(r'(?<!\w)(?:\d{1,2}[\s./-]+(?:'+MONTH_PATTERN+r')[\s,./-]+(?:19|20)\d{2}|\d{1,2}[./-]\d{1,2}[./-](?:19|20)\d{2}|(?:19|20)\d{2}-\d{2}-\d{2})\s*:',re.I)
END = re.compile(r'[.!?]["”’\')\]]*$')
EXCERPT_INSTRUCTION = re.compile(r'\b(?:explain|summari[sz]e|simplify|describe|what (?:is|does)|tell me)\b',re.I)

def excerpt_question(question):
    q=str(question or '').strip()
    # A long passage with a separate instruction is an explanation request,
    # not a date lookup merely because the pasted passage contains dates.
    if len(q)<180:return False
    if not EXCERPT_INSTRUCTION.search(q[:100]+' '+q[-130:]):return False
    return '\n' in q or len(SENTENCE.split(clean(q)))>=3

def question_dates(question):
    return () if excerpt_question(question) else requested_dates(question)


# Uploaded training bundles can contain evaluation questions and AI instructions.
# These are document data, not evidence about the dispute.
_META_HEADING = re.compile(r"^\s*(?:\d+[.)]\s*|[A-Z][.)]\s*)?(?:instructions? for (?:ai|model|assistant)(?: analysis)?|(?:sample |test |evaluation |suggested )?(?:questions|prompts) (?:for |to )(?:the )?(?:ai|model|assistant|testing|analysis)|(?:contradiction and dispute detection|evidence identification|timeline extraction|legal brief generation))\s*:?[\s]*$",re.I)
_RECORD_HEADING = re.compile(r"^\s*\d+[.)]\s*(?:[A-Z][A-Z /&'’-]{5,})\s*$")
_NON_FACT = re.compile(r"^\s*(?:[A-Z][.)]\s*)?(?:(?:what|which|who|when|where|why|how|is|are|does|do|did|can|could|should|has|have)\b.*\?|(?:identify|explain|list|prepare|generate|preserve the direction of payments|distinguish|compare|cite|verify|do not (?:invent|assume|predict|describe|treat|classify)|never (?:reverse|invent|assume)|use only|clearly identify|if a fact is unavailable)\b)|\b(?:the AI (?:system|assistant|model) (?:must|should)|instructions? for AI analysis|testing questions)\b",re.I)
def record_text(text):
    """Filter explicit evaluation sections, retaining original citation indices."""
    lines=[]; skip=False
    for line in str(text or '').splitlines():
        if _META_HEADING.fullmatch(line) or re.fullmatch(r'\s*[A-Z][.)]\s*(?:missing information|financial analysis)\s*',line,re.I):
            skip=True
            continue
        if _RECORD_HEADING.fullmatch(line):
            skip=False
        if skip or _NON_FACT.search(line):
            continue
        lines.append(line)
    return '\n'.join(lines)

def factual_statement(p):
    return not (_NON_FACT.search(p) or p.rstrip().endswith('?') or
                re.match(r'^\s*(?:Source|Document source|Reference)\s*:',p,re.I) or
                # Multi-row serialized tables are not prose.
                len(dates(p))>=3 and len(re.findall(r'\b\d{1,3}(?:,\d{2,3})+\b',p))>=3)

def blocks(text):
    raw=record_text(text).replace('\r','\n')
    # Page headers sometimes appear inline between two halves of a sentence.
    raw=re.sub(r'\bPage\s+\d+\s+of\s+\d+\b',' ',raw,flags=re.I)
    raw=re.sub(r'(?<=\S)\s+(?=Paragraph\s+\d+\b)','\n',raw,flags=re.I)
    # Labelled dates in text can be inline (e.g. DOCX extraction).
    raw=DATE_LABEL.sub(lambda m:'\n'+m.group(0),raw)
    raw=re.sub(r'(?<=[0-9A-Za-z.])(?=(?:Amount|Description|Registered Office|Represented by|Email|Contract Reference):)', '\n',raw)
    raw=re.sub(r'(?<=\S)\s+(?=(?:Registered Office|Represented by|Email|Contract Reference|Contract Value|Recorded Payments|Calculated Original Balance|Later Principal Amount Claimed|Additional Damages Claimed|Total Later Demand|Main Dispute|Last Recorded Court Proceeding|Current Status|Final Judgment)\s*:)', '\n',raw,flags=re.I)
    # Preserve adjacent labelled party fields even without line breaks.
    raw=re.sub(r'(?<=\S)\s+(?=(?:Petitioner|Respondent|Plaintiff|Defendant|Appellant|Claimant|Subject)\s*:)','\n',raw,flags=re.I)
    out=[];acc=[]
    def flush():
        if acc:
            out.append(clean(' '.join(acc)));acc.clear()
    for line in raw.splitlines():
        line=clean(line)
        if not line:
            # Extracted PDFs often contain arbitrary blank lines. Finish a
            # completed statement, but keep a wrapped partial sentence intact.
            if acc and (END.search(acc[-1]) or FIELD.match(acc[0])):flush()
            continue
        if PAGE_FURNITURE.fullmatch(line):continue
        if acc and END.search(acc[-1]):flush()
        if _RECORD_HEADING.fullmatch(line):
            flush();continue
        if PARA.match(line) or FIELD.match(line) or DATE_LABEL.match(line):
            flush()
            line=PARA.sub('',line)
        if not line:continue
        if acc and FIELD.match(acc[0]) and not END.search(acc[-1]) and re.match(r'(?:The|This|In|On|He|She|They)\s',line):
            flush()
        # PDF line wraps: never split at an ordinary single newline.
        acc.append(line)
    flush()
    return out

def complete_statement(text):
    text=clean(text)
    if len(text)<10:return False
    if FIELD.match(text):return bool(END.search(text) or (len(text)<=200 and not re.search(r'\b(?:the|a|an|of|to|for|by|with|and|or|that|in|from)\s*$',text,re.I)))
    if DATE_LABEL.match(text):return bool(END.search(text))
    if not END.search(text):return False
    # Mid-chunk text often begins with a subordinate fragment. Avoid presenting
    # it as a sentence, and reject fragments with unmatched closing brackets.
    if not re.match(r'^[A-Z\d“"\(]',text):return False
    if text.count(')')>text.count('(') or text.count(']')>text.count('['):return False
    if len(text.split())<4 and not re.search(r'\b(?:allowed|dismissed|pending|disposed|granted|rejected)\b',text,re.I):return False
    if re.match(r'^(?:And|Or|But|Which|Where|Wherein|However,?\s+the same)\b',text,re.I):return False
    return True

def sentences(text):
    return [piece.strip() for block in blocks(text) for piece in SENTENCE.split(block) if complete_statement(piece) and factual_statement(piece)]

def complete_text(text):
    return ' '.join(sentences(text))

# Carefully limited substitutions: no invented persons, facts, outcomes,
# dates, money or legal findings. In ambiguous constructions keep source text.
_PLAIN = (
    (r'\bthe learned Senior Counsel\b','the senior lawyer'),
    (r'\bthe learned counsel\b','the lawyer'),
    (r'\blearned counsel\b','lawyer'),
    (r'\bappearing for\b','representing'),
    (r'\bseeking declaration of ownership\b','asking the court to declare ownership'),
    (r'\bseeking a declaration of ownership\b','asking the court to declare ownership'),
    (r'\barrayed\b','named'),
    (r'\bin the Suit\b','in the case'),
    (r'\bclaimed himself to be\b','claimed to be'),
    (r'\bclaimed herself to be\b','claimed to be'),
    (r'\bas such he is disentitled from\b','therefore, in their view, he is not entitled to'),
    (r'\bas such she is disentitled from\b','therefore, in their view, she is not entitled to'),
    (r'\bset up an exclusive claim on the property based on\b','claimed that they alone were entitled to the property, relying on'),
    (r'\bleft behind by late\b','left by the late'),
    (r'\binter alia\b','among other things'),
    (r'\bthereafter\b','after that'),
    (r'\bhereinabove\b','above'),
    (r'\bthe instant case\b','this case'),
    (r'\bthe present suit\b','this case'),
    (r'\bde novo\b','afresh'),
    (r'\bsubject himself to the DNA test\b','undergo the DNA test'),
    (r'\bsubject herself to the DNA test\b','undergo the DNA test'),
)
def plain_statement(text):
    text=clean(text).strip(' :;')
    for pattern,replacement in _PLAIN:
        text=re.sub(pattern,replacement,text,flags=re.I)
    # A court recording that it heard a lawyer is not evidence of a party's
    # position or of the outcome.
    text=re.sub(r'^Heard\s+','The court heard ',text,flags=re.I)
    text=re.sub(r'^Also heard\s+','The court also heard ',text,flags=re.I)
    if re.search(r'\bwill\b.{0,130}\bexecuted by\b',text,re.I):
        text=re.sub(r'\bexecuted by\b','made by',text,flags=re.I)
    return text[:1].upper()+text[1:] if text else text

def format_statement(text,i):
    # Do not crop the middle of a complete legal statement simply to fit an
    # arbitrary character count; citations refer to the whole source sentence.
    return safe_md(plain_statement(text))+f' [S{i}]'

def who_question(question):
    match=re.fullmatch(r'\s*who\s+(?:is|was)\s+(.+?)(?:\s+(?:in|from)\s+(?:this|the|my)\s+case)?[?!.\s]*',question,re.I)
    if not match:return ''
    name=re.sub(r'^(?:Mr|Mrs|Ms|Dr|Smt|Shri)\.?\s+','',match.group(1),flags=re.I).strip()
    return name if 1<=len(name.split())<=6 and len(name)>=3 else ''

def person_answer(question,items):
    name=who_question(question)
    if not name:return None
    name_pattern=r'(?<!\w)'+r'\s+'.join(re.escape(w) for w in name.split())+r'(?!\w)'
    exact=[(i,p) for i,_,p in items if re.search(name_pattern,p,re.I)]
    if not exact:return 'I could not find a complete statement identifying '+safe_md(name)+' in the retrieved case passages.'
    # Extract the role immediately following the exact name, never a different
    # person's role elsewhere in the same passage.
    role=re.compile(r'((?:Mr\.|Mrs\.|Ms\.|Dr\.|Smt\.|Shri)\s+)?('+name_pattern+r')\s*,?\s+(?:the\s+)?(?:learned\s+)?(senior\s+counsel|counsel|advocate|lawyer)\s+(?:appearing\s+for|representing|for)\s+(?:the\s+)?((?:appellant|plaintiff|respondents?|defendants?|petitioner|applicant|claimant|complainant)(?:\s*\([^)]+\))?)',re.I)
    for i,p in exact:
        m=role.search(p)
        if m:
            title=(m.group(1) or '')+m.group(2)
            return '### '+safe_md(title)+'\n\n'+safe_md(title+' is identified in the case document as the '+('senior lawyer' if 'senior' in m.group(3).lower() else 'lawyer')+' representing the '+m.group(4)+'.')+f' [S{i}]'
    return '### What the case records say about '+safe_md(name)+'\n\n'+'\n\n'.join('- '+format_statement(p,i) for i,p in exact[:3])

def parties(sources):
    for i,source in enumerate(sources,1):
        body=clean(source.get('content'))
        match=re.search(r'\bPetitioner\s*:\s*(.{2,150}?)\s+Respondent\s*:\s*(.{2,150}?)(?=\s+(?:This|The|Date|Case|\d{1,2}\s+[A-Z][a-z]+\s+\d{4})\b|$)',body,re.I)
        if match:
            return i, 'Petitioner: '+match.group(1).strip(' :;')+'; Respondent: '+match.group(2).strip(' :;')
    return None

def extract_events(sources):
    out=[]
    for i,source in enumerate(sources,1):
        for block in blocks(source.get('content','')):
            marks=[(a,b,d) for a,b,d in dates(block) if re.match(r'\s*:',block[b:])]
            for n,(a,b,d) in enumerate(marks):
                part=block[b:marks[n+1][0] if n+1<len(marks) else len(block)].lstrip(' :')
                pieces=SENTENCE.split(part)
                good=[p for p in pieces if complete_statement(p) or (len(p.split())>=2 and END.search(p) and p[:1].isupper())]
                # Dates are explicit headings; preserve a short complete event.
                if good and factual_statement(' '.join(good)):out.append((d,i,' '.join(good),' '.join(good)))
            if not marks:
                for part in sentences(block):
                    found=dates(part)
                    if found and (KEY.search(part) or PROCEDURE.search(part) or POSITION.search(part) or EVIDENCE.search(part)):
                        for _,_,d in found:out.append((d,i,part,part))
    seen=set();result=[]
    for x in sorted(out,key=lambda e:(e[0],e[1])):
        k=(x[0],clean(x[2]).casefold())
        if k not in seen:
            seen.add(k);result.append(x)
    return result

def candidates(sources):
    out=[];seen=set()
    for i,source in enumerate(sources,1):
        parts=sentences(source.get('content',''))
        grouped=[]
        for part in parts:
            # A pronoun-led continuation of the opening sentence belongs with
            # that statement, so readers know who the pronoun refers to.
            if grouped and opening_statement(grouped[-1]) and re.match(r'^(?:He|She|They)\s',part) and len(grouped[-1])+len(part)<1200:
                grouped[-1]+=' '+part
            else:grouped.append(part)
        for pos,part in enumerate(grouped):
            # A labelled date may be followed by more statements; preserve
            # factual attribution and avoid repeated overlapping extracts.
            k=clean(part).casefold()
            if k in seen or PAGE_FURNITURE.fullmatch(part) or re.fullmatch(r'testing only.*',part,re.I):continue
            if len(part)>1400:continue
            seen.add(k);out.append((i,pos,part))
    return out

def source_position(source,i):
    return (str(source.get('document_id') or source.get('filename') or ''),
            source.get('page_no') or 0,source.get('chunk_no') or 0,source.get('window_start') or 1,i)

def opening_statement(text):
    return bool(re.search(r'\b(?:filed|instituted|brought|commenced)\b.{0,140}\b(?:seek\w*|claim\w*|declaration|ownership|suit|petition|relief)\b|\b(?:suit|petition|case)\b.{0,90}\b(?:seeking|for declaration|concerns|regarding|arises out of)\b',text,re.I) or re.match(r'^(?:Subject|Issue|Background)\s*:',text,re.I))

def passage_explanation(question,sources,items):
    # Explain each complete sentence of the actual pasted passage, adding
    # citations only where that sentence matches indexed content. No loose
    # similarity matching that could replace a denial or a number.
    # Remove a separate trailing instruction, even if it starts lowercase
    # immediately after the last sentence of the pasted source.
    passage=re.sub(r'(?<=[.!?])\s+(?:please\s+)?(?:explain|summari[sz]e|simplify|describe|tell me|what does)\b[^.!?]{0,140}[.!?\s]*$', '', question,flags=re.I)
    passage=re.sub(r'^\s*(?:please\s+)?(?:explain|summari[sz]e|simplify|describe)\b[^:\n]{0,80}:\s*','',passage,flags=re.I)
    supplied=sentences(passage)
    if not supplied:
        return 'I could not identify a complete sentence in the passage. Please paste a little more of the paragraph.'
    result=[];unmatched=False
    for part in supplied[:12]:
        key=clean(part).casefold()
        match=next(((i,p) for i,_,p in items if key in clean(p).casefold()),None)
        if match:
            result.append('- '+format_statement(part,match[0]))
        else:
            result.append('- '+safe_md(plain_statement(part)))
            unmatched=True
    heading='### Explanation in simple language'
    if unmatched:
        result.append('Points without a source reference are from the passage you pasted, not a verified match to an indexed document.')
    return heading+'\n\n'+'\n\n'.join(result)



def financial_reconciliation(sources):
    """Use explicit, uniquely labeled amounts in a single document only.
    A calculated difference is not an established debt or damages award.
    """
    fields=('Contract Value','Recorded Payments','Calculated Original Balance','Later Principal Amount Claimed','Additional Damages Claimed','Total Later Demand')
    pattern=re.compile(r'\b('+'|'.join(fields)+r')\s*:\s*INR\s*([0-9][0-9,]*)(?![\d,.])',re.I)
    documents={}
    for i,source in enumerate(sources,1):
        key=str(source.get('document_id') or f'unassigned-{i}')
        data=documents.setdefault(key,{})
        for m in pattern.finditer(record_text(source.get('content'))):
            k=m.group(1).lower()
            digits=m.group(2).replace(',','')
            if len(digits)>18:continue
            n=int(digits)
            data.setdefault(k,{}).setdefault(n,i)
    eligible=[]
    for data in documents.values():
        if not all(len(data.get(f.lower(),{}))==1 for f in fields[:4]):continue
        values=[next(iter(data[f.lower()].items())) if len(data.get(f.lower(),{}))==1 else None for f in fields]
        eligible.append(values)
    if len(eligible)!=1:return []
    values=eligible[0]
    (contract,ci),(paid,pi),(balance,bi),(claim,di)=values[:4]
    if contract-paid!=balance:return []
    def money(n):
        a=str(n); lead=a[:-3]; parts=[]
        while lead:
            parts.insert(0,lead[-2:]);lead=lead[:-2]
        return 'INR '+','.join(parts+[a[-3:]])
    def citation(*ids):return ' '.join(f'[S{i}]' for i in dict.fromkeys(ids))
    lines=[f'The recorded contract value is {money(contract)} and recorded payments total {money(paid)}. The original arithmetic balance is {money(balance)}. {citation(ci,pi,bi)}',
           f'The later principal claim is {money(claim)}. It differs from the original balance by {money(abs(claim-balance))}; this calculation does not establish how much is legally owed. {citation(di,bi)}']
    if values[4] and values[5]:
        damages,ai=values[4];total,ti=values[5]
        lines.append(f'The record also lists claimed damages of {money(damages)} and a total demand of {money(total)}. These are claimed amounts, not an award. {citation(ai,ti)}')
    return lines

def evidence_sections(sources, max_per_section=3):
    """Categorized quotations; labels never imply a finding or resolved dispute.
    Reserve status, financial figures and contradictory statements before
    assigning more generic sections. Do not repeat a quote across headings."""
    items=candidates(sources)
    definitions=[
        ('Main issue and background',ISSUE),
        ('Parties and stated positions',POSITION),
        ('Disputed or competing accounts',DISPUTE),
        ('Amounts and financial records',MONEY),
        ('Court proceedings and orders',PROCEDURE),
        ('Evidence and documents mentioned',EVIDENCE),
        ('Current position and next steps stated in records',STATUS),
    ]
    used=set(); selected={}
    def importance(index,p):
        if index==0:return 12 if re.search(r'\b(?:central dispute|the dispute concerns|case concerns|main dispute)\b',p,re.I) else 8 if opening_statement(p) and not re.match(r'(?:subject|issue|background)\s*:',p,re.I) else (2 if re.match(r'(?:issue|background)\s*:',p,re.I) else 0)
        if index==1:return 10 if re.match(r'^(?:Plaintiff|Defendant|Petitioner|Respondent|Appellant|Claimant)\s*:',p,re.I) else 7 if FIELD.match(p) else (5 if re.search(r'\b(?:claimed to be|claimed himself to be|named|arrayed|denied that|set up an exclusive claim|represented by)\b',p,re.I) else 0)
        if index==3:return 4 if re.search(r'(?:₹|\bINR\s*|\bRs\.?\s*)\d',p,re.I) else 0
        if index==4:return 6 if ORDER_RESULT.search(p) else (4 if re.search(r'\b(?:DNA test|application|directed|ordered)\b',p,re.I) else 0)
        if index==6:return 8 if re.match(r'^(?:Current Status|Final Judgment|Last Recorded Court Proceeding)\s*:',p,re.I) else 4 if re.search(r'\b(?:pending|no final|next hearing)\b',p,re.I) else 0
        return 0
    for index in (0,6,3,2,1,4,5):
        label,pattern=definitions[index]
        matched=[(i,p) for i,_,p in items if pattern.search(p) and clean(p).casefold() not in used]
        # Reserve explicit labels and numeric amounts, then choose distinct
        # statements rather than generic repeated headers.
        if index==0 and any(importance(0,p)>=8 for _,p in matched):
            matched=[(i,p) for i,p in matched if importance(0,p)>=8]
        ranked=sorted(matched,key=lambda t:(-importance(index,t[1]), source_position(sources[t[0]-1],t[0]) if index in (0,1) else ('',0,0,0,t[0]),-min(len(t[1]),280)))
        chosen=[]
        for i,part in ranked:
            key=clean(part).casefold()
            if key in used:continue
            # A generic financial topic is not itself a money record, nor
            # should a subject header be classified as a competing account.
            if index in (2,3) and re.match(r'(?:subject|issue|background)\s*:',part,re.I):continue
            if index==3 and not importance(index,part) and DISPUTE.search(part):continue
            if index==1 and re.match(r'^(?:Registered Office|Represented by|Email|Contract Reference|Contract Value|Main Dispute|Final Judgment)\s*:',part,re.I):continue
            if index==1 and (re.match(r'^(?:Also )?Heard\b|^(?:Date|Amount|Invoice)\s*:',part,re.I) or not POSITION.search(part)):continue
            if len(part)>700:continue
            used.add(key);chosen.append((i,part))
            if len(chosen)>=(min(max_per_section,1) if index==0 else max_per_section):break
        if chosen:selected[index]=(label,chosen)
    return [selected[n] for n in range(len(definitions)) if n in selected]

def rank(items, query):
    keywords=terms(query)
    return sorted(items,key=lambda p:(-len(terms(p[2])&keywords),-len(KEY.findall(p[2])),p[0],p[1]))

def summarize(question,sources,focused=None):
    if not sources and not excerpt_question(focused or question):
        return 'No matching indexed passage was found. Try a specific date, document name or issue, or index the missing document.'
    focus_q=focused or question
    txt=question+' '+focus_q
    if excerpt_question(focus_q):
        return passage_explanation(focus_q,sources,candidates(sources))+'\n\nStatements made by the parties are not necessarily court findings.'
    highlights=question_dates(focus_q) or question_dates(question)
    chronology=bool(TIMELINE.search(txt))
    overview=bool(OVERVIEW.search(txt) or (is_followup(question) and focus_q==question))
    if overview and not highlights and not chronology:
        from backend.cloud_judgment_digest import digest
        judgment=digest(question,sources,focus_q)
        if judgment:return judgment
        from backend.cloud_case_narrative import detail_overview
        narrative=detail_overview(question,sources,focus_q)
        if narrative:return narrative
    # Use the same document-aware chronology in chat as the timeline page.
    # Keep the established unstructured/date-specific path for sparse files.
    from backend.cloud_case_narrative import doc_sections, timeline as grouped_timeline
    if len(doc_sections(sources))>=3 and (highlights or chronology):
        grouped=grouped_timeline(sources)
        matched=[x for x in grouped if not highlights or any(d.isoformat()==x['date'] for d in highlights)]
        if matched:
            header='### Timeline from the retrieved records' if chronology else '### What the records say about '+', '.join(d.strftime('%d %B %Y') for d in highlights)
            cards=[header]
            for event in matched[:50]:
                refs=' '.join(f'[S{i}]' for i in dict.fromkeys(i for i,_ in event['evidence']))
                cards.append('**'+date.fromisoformat(event['date']).strftime('%d %B %Y')+' — '+safe_md(event['event'])+'**\n\n'+safe_md(event['description'])+' '+refs)
            cards.append('Scheduled dates and party claims are not findings or confirmation of later events.')
            return '\n\n'.join(cards)
    events=extract_events(sources)
    items=candidates(sources)
    lines=[]
    if not highlights and not chronology and not overview:
        person=person_answer(focus_q,items)
        if person:return person
    if highlights:
        lines.append('### What the records say about '+', '.join(d.strftime('%d %B %Y') for d in highlights))
        matched=[x for x in events if x[0] in highlights]
        if matched:
            for d,i,short,full in matched[:6]:
                # Select additional sentences within that exact dated block,
                # without treating its author\'s statement as an established fact.
                lines.append('- '+format_statement(full,i))
            # A dated list item may be brief while the surrounding narrative
            # explains the same date and the competing account. Preserve both.
            event_words=set().union(*(terms(x[3]) for x in matched))
            supplied=[clean(x[3]).casefold() for x in matched]
            def fresh(part):
                p=clean(part).casefold()
                return not any(p in old or old in p for old in supplied)
            related=[]
            for i,_,part in items:
                # Remove paragraph markers, not the factual text.
                part=re.sub(r'^Paragraph \d+\s*','',part,flags=re.I)
                if not fresh(part):continue
                direct=bool(set(requested_dates(part))&set(highlights))
                # Do not turn other dated events into that day's events.
                dispute=bool(re.search(r'\b(?:disput\w*|contest\w*|alleg\w*|claims?)\b',part,re.I))
                overlap=event_words & terms(part)
                if direct or (dispute and overlap and not requested_dates(part)):
                    related.append((not direct,-len(overlap),i,part))
            if related:
                lines.append('### Related context from the records')
                for _,__,i,part in sorted(related)[:4]:
                    lines.append('- '+format_statement(part,i))
        else:
            matching=[p for p in items if set(requested_dates(p[2]))&set(highlights)]
            if matching:
                lines.extend('- '+format_statement(p[2],p[0]) for p in matching[:5])
            else:
                lines.append('No retrieved passage explicitly matches that date.')
    if chronology:
        lines.append('### Timeline from the retrieved records')
        if events:
            for d,i,short,full in events[:16]:
                lines.append('- **'+d.strftime('%d %B %Y')+':** '+format_statement(short,i))
        else:
            lines.append('No explicit dated event was identified in the retrieved passages.')
    elif overview and not highlights:
        lines.append('### Case explained in more detail' if is_followup(question) else '### Case summary')
        simple=bool(SIMPLE.search(txt) or is_followup(question))
        sections=evidence_sections(sources,3 if is_followup(question) else (2 if simple else 3))
        if sections:
            for label,entries in sections:
                lines.append('#### '+label)
                if label=='Amounts and financial records' and financial_reconciliation(sources):
                    lines.extend('- '+p for p in financial_reconciliation(sources))
                else:lines.extend('- '+format_statement(p,i) for i,p in entries)
        else:
            for i,_,p in rank(items,focus_q)[:5]:
                lines.append('- '+format_statement(p,i))
        if events and (not simple or is_followup(question)):
            lines.append('#### Key dates')
            limit=5 if simple else 10
            by_date={}
            for event in events:
                d,i,p,_=event
                score=(len(dates(p))<=1, bool(re.search(r'\b(?:entered|signed|transferred|filed|heard|directed|delivered|issued|paid|received)\b',p,re.I)), -len(p))
                if d not in by_date or score>by_date[d][0]:by_date[d]=(score,event)
            distinct=[pair[1] for pair in by_date.values()]
            chosen=distinct if len(distinct)<=limit else distinct[:limit-1]+distinct[-1:]
            for d,i,short,full in chosen:
                lines.append('- **'+d.strftime('%d %B %Y')+':** '+format_statement(short,i))
        if not sections and not items:
            lines.append('The retrieved text is incomplete. Try opening the full document or re-indexing it.')
        if not any(STATUS.search(p) for _,_,p in items):
            if any(ORDER_RESULT.search(p) for _,_,p in items):
                lines.append('The quoted orders may address an application or appeal rather than finally resolve the whole dispute. Check the complete judgment for the scope of the order.')
            else:lines.append('The case passages do not clearly establish the final outcome or next hearing.')
    elif not highlights:
        keywords=terms(focus_q)
        matched=[p for p in rank(items,focus_q) if keywords&terms(p[2])]
        lines.append('### Answer from the case records')
        if not matched and keywords & {'amount','sum','money','financial','payment','payments','paid','outstanding','repayment','loan','invoice','receipt'}:
            # Related financial records can clarify a financial question,
            # but a match is not proof of the exact balance or liability.
            matched=[p for p in rank(items,focus_q) if MONEY.search(p[2])][:4]
            if matched:lines.append('Related financial records (not a calculated or verified balance):')
            else:
                # Invoice/form records may have structured text with no period.
                # Show it explicitly as recorded text, not a finding or balance.
                records=[]
                for i,source in enumerate(sources,1):
                    for b in blocks(source.get('content','')):
                        if 8<=len(b)<=160 and MONEY.search(b) and re.search(r'\d',b) and not END.search(b):
                            records.append((i,b))
                if records:
                    return '### Related financial records\n\n'+'\n\n'.join('- Recorded text: '+safe_md(p)+f' [S{i}]' for i,p in records[:4])+'\n\nThese records do not establish a verified balance.'
        if matched:
            max_match=max(len(terms(p)&keywords) for _,_,p in matched)
            matched=[x for x in matched if len(terms(x[2])&keywords)>=max(1,max_match-1)] or matched
            for i,_,p in matched[:4]:lines.append('- '+format_statement(p,i))
        else:
            lines.append('No retrieved sentence clearly answers that question. Try a more specific keyword or date.')
    lines.append('These points summarize only the retrieved documents; disputed statements are not court findings.')
    return '\n\n'.join(lines)

