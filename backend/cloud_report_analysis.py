"""Deterministic case briefing over bounded private passages; no network calls.

Statements are copied from indexed material. Arithmetic is performed only on
unambiguous, labeled INR totals within the same document. A calculated balance
is not an adjudicated debt. Prompt-like material is not treated as a case fact.
"""
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from dataclasses import dataclass
import re
from backend import cloud_case_summary as cs
from backend.cloud_quality import MAX_ROWS, unique_rows

@dataclass(frozen=True)
class Fact:
    source: int
    text: str
    section: str = ''

# Repair obvious concatenated labeled fields in older DOCX indexes, without
# changing stored passages. New extraction also preserves Word line breaks.
LABELS=(
    'Case Number','Case Type','Filing Date','Current Status','Case Title',
    'Petitioner / Plaintiff','Respondent / Defendant','Petitioner','Respondent',
    'Registered Office','Represented by','Email','Contract Reference','Disputed Amount',
    'Additional Claimed Damages','Total Amount Claimed','Nature of Dispute',
    'Contract Value','Recorded Payments','Recorded Verified Payments','Total Verified Payments','Contractual Balance','Calculated Original Balance',
    'Later Principal Amount Claimed','Additional Damages Claimed','Claimed Disruption Loss / Damages','Total Later Demand',
    'Main Dispute','Last Recorded Court Proceeding','Final Judgment',
)
LABEL_RE=re.compile(r'(?<!\n)(?=(?:'+'|'.join(re.escape(x) for x in sorted(LABELS,key=len,reverse=True))+r')\s*:)')
HEADING=re.compile(r'^\s*\d{1,2}\.\s+([A-Z][A-Z\s&/’\x27-]{5,100})\s*$')
META=re.compile(r'\b(?:questions? for (?:legal document intelligence )?testing|instructions? for ai|prompt injection|training questions?|ai analysis instructions)\b',re.I)
INSTRUCTION=re.compile(r'^\s*(?:use the following questions|do not (?:invent|assume|predict|classify|treat)|never (?:reverse|invent)|cite the actual|if a fact is unavailable|clearly identify|preserve the direction|explain calculations|identify the .*\?|what .*\?|which .*\?|how .*\?|why .*\?)',re.I)
AMOUNT=r'(?:INR\s*|Rs\.?\s*|₹\s*)(\d+(?:,\d+)*(?:\.\d{1,2})?)(?![\d,]|\.\d)'
# Ordered, explicit labels. Never infer one of these fields from an arbitrary amount.
MONEY_FIELDS=(
    ('contract','Contract value',r'(?:total\s+)?contract(?:ual)?\s+(?:value|amount)|agreement\s+value'),
    ('invoices','Invoice total',r'(?:total\s+(?:value\s+of\s+)?invoices?|invoice\s+total|invoices?\s+total(?:ing)?|two invoices total)'),
    ('payments','Recorded payments',r'(?:total\s+)?recorded\s+(?:verified\s+)?payments|total\s+verified\s+payments|(?:total\s+)?payments\s+(?:recorded|total(?:ing)?)|total\s+payments'),
    ('balance','Original balance (stated)',r'contractual\s+balance|calculated\s+original\s+balance|original\s+(?:outstanding\s+)?balance|simple\s+balance|stated\s+balance|original\s+outstanding\s+amount'),
    ('demand','Later principal claimed',r'later\s+principal\s+amount\s+claimed|later\s+principal\s+(?:claim|demand)|principal\s+amount\s+claimed|claimed\s+principal(?:\s+amount)?'),
    ('damages','Additional damages claimed',r'additional\s+(?:claimed\s+damages|damages\s+claimed|damages)|claimed\s+additional\s+damages|claimed\s+disruption\s+loss(?:\s*/\s*damages)?'),
    ('total','Total later demand',r'total\s+(?:later\s+demand|amount\s+claimed|claim(?:ed)?\s+amount|demand)'),
)
MONEY_PATTERNS=[(key,label,re.compile(r'^\s*(?:the\s+)?(?:'+pat+r')\s*(?::\s*|(?:is|was|were|are|of|amounts? to|total(?:ed|led)?)\s+)?'+AMOUNT,re.I)) for key,label,pat in MONEY_FIELDS]
POSITION_P=re.compile(r'\b(?:petitioner|plaintiff|claimant|complainant|applicant)\b',re.I)
POSITION_R=re.compile(r'\b(?:respondent|defendant|opposite party)\b',re.I)
ISSUE=re.compile(r'\b(?:disput\w*|inconsisten\w*|reconcil\w*|uncertain|undetermined|not (?:establish\w*|explain\w*|verif\w*)|requires? (?:examination|verification))\b',re.I)
MISSING=re.compile(r'\b(?:not (?:included|attached|available|provided|supplied|recorded)|missing|no independent|not contain|not provide|incomplete|unavailable)\b',re.I)
PROCEEDING=re.compile(r'\b(?:court|hearing|filed|petition|trial|order|adjourn\w*|judgment|proceeding)\b',re.I)
FINANCE=re.compile(r'\b(?:payment|invoice|contract|demand|balance|amount|damages|claim|reconcil\w*)\b',re.I)

def norm(t):
    return re.sub(r'\s+',' ',str(t or '')).strip(' \t')

def report_facts(rows):
    facts=[]; seen=set(); section_by_doc={}
    order=sorted(range(len(rows)),key=lambda i:(str(rows[i].get('document_id')),rows[i].get('chunk_no',0),rows[i].get('window_start',1)))
    for i in order:
        r=rows[i]; doc=str(r.get('document_id')); section=section_by_doc.get(doc,'')
        # Preserve newlines; repair old collapsed labels in bounded excerpts.
        raw=LABEL_RE.sub('\n',r['content'])
        for line in raw.splitlines():
            line=norm(line)
            if not line:continue
            h=HEADING.fullmatch(line)
            if h:
                section=h.group(1).casefold()
                continue
            if META.search(line) and (len(line)<140 or line.startswith('12.')):
                section='instructions for ai'
                continue
            if META.search(section) or INSTRUCTION.search(line) or line.endswith('?'):continue
            if len(line)<8 or re.match(r'^(?:paragraph \d+|page \d+|source:)\b',line,re.I):continue
            # Split actual complete sentences, not every occurrence of punctuation.
            parts=cs.SENTENCE.split(line)
            for part in parts:
                part=norm(part)
                if len(part)<8 or part.endswith('?') or INSTRUCTION.search(part):continue
                # Generic title lines and citation metadata are not case facts.
                key=(doc,part.casefold())
                if key in seen:continue
                seen.add(key);facts.append(Fact(i,part,section))
        section_by_doc[doc]=section
    return facts

def amount_value(s):
    # Permit correct Indian/western grouping or plain digits; reject malformed OCR.
    integer=s.split('.')[0]
    if ',' in integer and not (re.fullmatch(r'\d{1,3}(?:,\d{3})+',integer) or re.fullmatch(r'\d{1,2}(?:,\d{2})*,\d{3}',integer)):
        return None
    try:
        n=Decimal(s.replace(',',''))
        return n if 0<=n<=Decimal('1000000000000000') else None
    except InvalidOperation:return None

def money_fmt(n):
    fixed=f'{n:.2f}'; integer,frac=fixed.split('.')
    if len(integer)>3:
        tail=integer[-3:]; head=integer[:-3];groups=[]
        while head:groups.insert(0,head[-2:]);head=head[:-2]
        integer=','.join(groups+[tail])
    return 'INR '+integer+('.'+frac if frac!='00' else '')

def financial(facts,rows):
    matches=defaultdict(dict)
    for fact in facts:
        for name,label,pattern in MONEY_PATTERNS:
            for m in pattern.finditer(fact.text):
                n=amount_value(m.group(1))
                if n is not None:
                    # Prefer exact field labels over vague narrative, retain
                    # same-value sources from the document with the labeled totals.
                    values=matches[name].setdefault(n,[])
                    if len(values)<12:values.append(fact)
    fields=[]
    for name,label,_ in MONEY_FIELDS:
        values=matches.get(name,{})
        if not values:continue
        ordered=list(values.items())
        for n,fs in ordered[:3]:
            # Prefer explicit final/summary label, otherwise use original citation.
            f=max(fs,key=lambda e:(bool(re.match(r'[^:]{2,55}:\s*(?:INR|Rs\.?|₹)',e.text,re.I)),'status' in e.section))
            fields.append((label,money_fmt(n),f.source))
        if len(ordered)>3:fields.append((label,'More than three distinct amounts; review originals.',ordered[3][1][0].source))
    calculations=[]
    def unique(key):
        v=matches.get(key,{})
        return next(iter(v.items())) if len(v)==1 else None
    # Do not infer from a price alone, cross-case invoices, or ambiguous totals.
    # Require a recorded balance or explicit total invoice amount. For contract
    # total only, call it a contract-minus-payments calculation, not an invoice balance.
    base=unique('invoices') if matches.get('invoices') else unique('contract')
    paid=unique('payments'); stated=unique('balance'); demand=unique('demand')
    def shared_refs(*values):
        if any(x is None for x in values):return None
        groups=[{str(rows[f.source].get('document_id')) for f in v[1]} for v in values]
        shared=set.intersection(*groups)
        if not shared:return None
        doc=sorted(shared)[0]
        return list(dict.fromkeys(next(f.source for f in v[1] if str(rows[f.source].get('document_id'))==doc) for v in values))
    if base and paid and (unique('invoices') or stated) and (refs:=shared_refs(base,paid)) and base[0]>=paid[0]:
        balance=base[0]-paid[0]
        basis='Invoice total' if unique('invoices') else 'Contract value'
        calculations.append((f'{basis} minus recorded payments: {money_fmt(base[0])} − {money_fmt(paid[0])} = {money_fmt(balance)}. This is arithmetic on recorded figures, not a finding of liability.',refs))
        if stated and stated[0]!=balance and (r:=shared_refs(base,paid,stated)):
            calculations.append((f'The stated original balance ({money_fmt(stated[0])}) differs from the calculated balance ({money_fmt(balance)}); reconcile against the original records.',r))
        if demand and demand[0]!=balance and (r:=shared_refs(base,paid,demand)):
            difference=abs(demand[0]-balance)
            calculations.append((f'The later principal claim differs from that calculated balance by {money_fmt(difference)}. Verify the additional components; the discrepancy alone does not establish wrongdoing or liability.',r))
    damages=unique('damages'); total=unique('total')
    if demand and damages and total and (r:=shared_refs(demand,damages,total)):
        sum_claim=demand[0]+damages[0]
        if sum_claim==total[0]:
            calculations.append((f'Claimed principal plus claimed damages: {money_fmt(demand[0])} + {money_fmt(damages[0])} = {money_fmt(sum_claim)}; this matches the stated total demand, not a court award.',r))
        else:
            calculations.append((f'Claimed principal and damages add to {money_fmt(sum_claim)}, not the stated total of {money_fmt(total[0])}; verify the stated calculation.',r))
    ambiguous=[(label,matches[key]) for key,label,_ in MONEY_FIELDS if len(matches.get(key,{}))>1]
    for label,values in ambiguous[:3]:
        refs=[fs[0].source for fs in list(values.values())[:3]]
        calculations.append((f'{label}: multiple distinct recorded amounts; no single value assumed.',refs))
    return fields,calculations

def heading_or_label(f):
    return bool(re.match(r'^(?:case number|case title|court|petitioner(?: / plaintiff)?|respondent(?: / defendant)?|current status|final judgment|last recorded court proceeding|main dispute|nature of dispute|disputed amount|registered office|represented by|email)\s*:',f.text,re.I))

def first_actor(text,own,other):
    a=own.search(text);b=other.search(text)
    return a is not None and (b is None or a.start()<b.start())

def choose(items,limit,score=lambda f:0,used=None):
    used=used if used is not None else set()
    result=[]
    for f in sorted(items,key=lambda f:(-score(f),-min(len(f.text),220),f.source)):
        key=f.text.casefold()
        # near-duplicates from overlapping windows or shorter repeated labels.
        if key in used or any(len(key)>30 and (key in x or x in key) for x in used if len(x)>30):continue
        used.add(key);result.append(f)
        if len(result)>=limit:break
    return result

def make_brief(rows):
    rows=list(unique_rows(rows))[:MAX_ROWS]
    facts=report_facts(rows)
    # Structured case identities from explicit labels only.
    metadata=[]
    fields=(('Case number',r'case number'),('Court',r'court'),('Case type',r'case type'),('Petitioner / plaintiff',r'petitioner(?: / plaintiff)?'),
        ('Respondent / defendant',r'respondent(?: / defendant)?'),('Contract reference',r'contract reference'),('Filing date',r'filing date'),
        ('Current status',r'current status'),('Last recorded proceeding',r'last recorded court proceeding'),('Final judgment',r'final judgment'))
    for label,pat in fields:
        found=[]
        for f in facts:
            m=re.match(r'^'+pat+r'\s*:\s*(.+)$',f.text,re.I)
            if m and len(m.group(1))>1:
                value=m.group(1).strip()
                if value.casefold() not in {v.casefold() for v,_ in found}:found.append((value,f.source))
        if found:
            if label=='Current status' and all(re.search(r'\bpending\b',v,re.I) and not re.search(r'\b(?:not pending|no longer pending|disposed|closed|dismissed|decided)\b',v,re.I) for v,_ in found):
                found=found[:1]
            for value,i in found[:2]:metadata.append((label,cs.trim(value,170),i))
    if not any(label=='Current status' for label,_,_ in metadata):
        status=[f for f in facts if cs.STATUS.search(f.text)]
        status.sort(key=lambda f:(-bool(re.search(r'no final (?:finding|order|judgment)|remains pending|case is pending',f.text,re.I)),f.source))
        for f in status[:3]:metadata.append(('Recorded procedural status',cs.trim(f.text,180),f.source))
    used=set()
    usable=[f for f in facts if len(f.text)>=24 and not heading_or_label(f) and not f.text.endswith(':')]
    background=choose([f for f in facts if re.match(r'^(?:main dispute|nature of dispute|subject)\s*:',f.text,re.I) or 'background' in f.section or 'agreement' in f.section],2,
                     lambda f:6*bool(re.match(r'^(?:main dispute|nature of dispute|subject)',f.text,re.I))+4*bool(re.search(r'entered into|agreed to supply|commercial supply agreement',f.text,re.I)),used)
    issues=choose([f for f in usable if 'inconsisten' in f.section or 'verification' in f.section or ISSUE.search(f.text)],4,
                  lambda f:5*bool(re.search(r'reconcil|independent technical|technical acceptance|not establish|undetermined',f.text,re.I))+2*bool('inconsisten' in f.section),used)
    missing=choose([f for f in facts if ('not available' in f.section or 'missing information' in f.section or MISSING.search(f.text)) and not heading_or_label(f) and not f.text.endswith(':') and len(f.text)>=14],7,
                   lambda f:5*bool(re.search(r'reconcil|bank statement|technical inspection|supporting bill|final judgment|invoice|copy|copies|proof of delivery',f.text,re.I))+2*bool('not available' in f.section),used)
    positions=[f for f in usable if not re.search(r'\b(?:not been established|not established by|no final court finding|remain[s]? disputed|not a court finding)\b',f.text,re.I)]
    claims=choose([f for f in positions if ("petitioner" in f.section and "claim" in f.section) or (first_actor(f.text,POSITION_P,POSITION_R) and re.search(r'\b(?:claim\w*|states?|assert\w*|request\w*|demand\w*|alleg\w*)\b',f.text,re.I))],4,
                  lambda f:4*bool('petitioner' in f.section and 'claim' in f.section)+3*bool(re.search(r'recovery|outstanding|replacement|technical|inspection|delivery|damages',f.text,re.I)),used)
    defenses=choose([f for f in positions if ("respondent" in f.section and ("defens" in f.section or "reply" in f.section)) or (first_actor(f.text,POSITION_R,POSITION_P) and re.search(r'\b(?:disput\w*|deni\w*|reject\w*|argu\w*|claims?|states?)\b',f.text,re.I))],4,
                    lambda f:4*bool('respondent' in f.section and 'defens' in f.section)+4*bool(re.search(r'principal|technical acceptance|routers|additional.*charges|late|delay',f.text,re.I)),used)
    dated=[]
    for f in facts:
        if heading_or_label(f) or re.match(r'^source:',f.text,re.I):continue
        dates=cs.dates(f.text)
        if not dates:continue
        a,b,d=dates[0]
        # Explicit date headings (Indian day-month-year) or dated statements,
        # not a list of unrelated date mentions and not unsupported inference.
        heading=a==0 and bool(re.match(r'\s*[:–—-]',f.text[b:]))
        if heading:
            event=f.text[b:].lstrip(' :–—-')
            if len(event)<5:continue
        elif (PROCEEDING.search(f.text) or FINANCE.search(f.text)) and len(f.text)>=25:
            event=f.text
        else:continue
        points=(5 if heading else 0)+4*bool(PROCEEDING.search(event))+2*bool(FINANCE.search(event))+4*bool(re.search(r'legal notice|final payment demand|settlement|independent technical|outstanding payment reminder',event,re.I))
        dated.append((d,points,event,f.source))
    bydate={}
    for d,score,event,i in dated:
        if d not in bydate or score>bydate[d][0]:bydate[d]=(score,event,i)
    available=sorted(bydate)
    if len(available)>12:
        chosen={available[0],available[-1]}
        # Retain important proceedings and financial milestones, not just earliest dates.
        ranked=sorted(available[1:-1],key=lambda d:(-bydate[d][0],d))
        chosen.update(ranked[:10]);available=sorted(chosen)
    timeline=[(d,bydate[d][1],bydate[d][2]) for d in available]
    financial_rows,calculations=financial(facts,rows)
    return {'rows':rows,'metadata':metadata,'background':background,'claims':claims,'defenses':defenses,
        'issues':issues,'missing':missing,'timeline':timeline,'timeline_total':len(bydate),
        'financial':financial_rows,'calculations':calculations}
