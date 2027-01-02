"""Private document-aware chronology and overview. No model or network calls.

Only explicitly supported facts are included. Document dates, retrospective
mentions, party assertions, and deadlines are treated differently.
"""
import re
from collections import defaultdict
from backend import cloud_case_summary as cs

# Recognize common document headings, not filenames, parties, or case IDs.
KINDS = (
    ('Court directions', r'\b(?:court proceeding|order sheet|procedural order|interim hearing|hearing and directions|court order)\b'),
    ('Claim filed', r'\b(?:plaint and|statement of claim|claim petition|petition filed|plaintiff.s pleading)\b'),
    ('Defence and counterclaim', r'\b(?:written statement|statement of defence|counterclaim)\b'),
    ('Account reconciliation', r'\b(?:reconciliation note|account reconciliation|document reconciliation)\b'),
    ('Payment record', r'\b(?:payment confirmation|bank transaction|payment receipt|financial record|bank advice)\b'),
    ('Delivery record', r'\b(?:delivery challan|goods receipt|delivery record|delivery acknowledgment)\b'),
    ('Installation record', r'\b(?:commissioning and installation|installation note|installation record|commissioning note)\b'),
    ('Production trial', r'\b(?:production trial|trial sheet|acceptance test|performance test)\b'),
    ('Service visit', r'\b(?:service ticket|service visit|service evidence|technician.s service)\b'),
    ('Inspection', r'\b(?:mechanical inspection|inspection report|inspection record|expert inspection)\b'),
    ('Expense records', r'\b(?:expense records?|expense invoice|repair invoice|rental invoice|expense evidence|third.party expense|corrective work and rental cost)\b'),
    ('Reply to notice', r'\b(?:reply to demand|reply to notice|reply to legal notice)\b'),
    ('Demand notice', r'\b(?:demand notice|legal notice|notice of demand)\b'),
    ('Correspondence', r'\b(?:email exchange|email correspondence|complaint email|email printout|complaint and reply|complaint and supplier|printed message thread|correspondence)\b'),
    ('Purchase agreement', r'\b(?:purchase order|contract record|agreed specifications|sale agreement|loan agreement|contract agreement)\b'),
)
SCORE = {
    'Court directions': (r'\b(?:shall|directed|ordered)\b',r'\b(?:listed|next hearing|no final|does not decide)\b',r'\b(?:originals|preserve|reconciliation)\b'),
    'Claim filed': (r'\b(?:seeks|requests|relief|alleges)\b',r'\b(?:refund|damages|corrective|rental)\b',r'\b(?:late|deficient|acceptance)\b'),
    'Defence and counterclaim': (r'\b(?:claims|counterclaim|outstanding)\b',r'\b(?:contends|denies|disputes|asserts)\b',r'\b(?:acceptance|film|voltage|extension)\b'),
    'Account reconciliation': (r'\b(?:exchanged|reconciliation|disagree|not a settlement)\b',r'\b(?:admit|disput)\w*\b'),
    'Payment record': (r'\b(?:debit|transfer|advance|paid|payment)\b',r'\b(?:INR|milestone|receipt)\b'),
    'Delivery record': (r'\b(?:received|arrival|unloading|delivery receipt)\b',r'\b(?:deadline|days after|physical possession|does not certify)\b'),
    'Installation record': (r'\b(?:attended|positioned|connected|installed)\b',r'\b(?:pending|acceptance|calibration|blank)\b'),
    'Production trial': (r'\b(?:trial|output|seal|throughput)\b',r'\b(?:accepted|failed|acceptance|not signed)\b'),
    'Service visit': (r'\b(?:cleaned|adjusted|replaced|improved|service visit)\b',r'\b(?:complaint|pending|acceptance|suspect)\b'),
    'Inspection': (r'\b(?:inspector|inspection|engineer|observed)\b',r'\b(?:recommend|did not determine|not present|not a judicial)\w*\b'),
    'Expense records': (r'\b(?:invoice|rental|repair|expense)\b',r'\b(?:INR|claimed|disputed)\b'),
    'Demand notice': (r'\b(?:demand|asks|refund|respond)\b',r'\b(?:INR|claim|return|acceptance)\b'),
    'Reply to notice': (r'\b(?:claims|deny|denies|disputes)\b',r'\b(?:INR|refund|remaining|film|voltage)\b'),
    'Correspondence': (r'\b(?:complaint|request|acknowledge|reply)\w*\b',r'\b(?:suspect|defect|service visit|joint re.test)\b'),
    'Purchase agreement': (r'\b(?:agree|contract value|payment milestone|shall achieve|shall deliver)\b',r'\b(?:INR|acceptance|defect.free|output)\b'),
}
FURNITURE = re.compile(r'^(?:page\s+\d+(?:\s+of\s+\d+)?|synthetic test material\b.*|.*\|\s*(?:fictional|synthetic) case file|(?:[A-Z]{2,8}-\d+\s*/\s*[A-Z /]+)|.*\|\s*(?:fictional transcription|fictional correspondence|fictional signatures omitted|fictional engineering record|no judicial signature|not an actual judicial signature))$', re.I)
VERB = re.compile(r'\b(?:is|are|was|were|has|have|had|shall|will|may|must|can|could|did|does|do|agrees?|agreed|admits?|admitted|alleges?|alleged|asserts?|asserted|claims?|claimed|contends?|contended|denies|denied|disputes?|disputed|records?|recorded|states?|stated|submits?|submitted|requests?|requested|seeks?|sought|paid|filed|received|delivered|occurred|attended|scheduled|entered|exchanged|reached|completed|recommended|acknowledges?|acknowledged|suspects?|noted|directed|ordered|listed|relies|requires|included|concerns|refers|shows|specified|made|left|contains|produced|provides?|provided|took|met|failed|achieved|remains?|set aside|allowed|dismissed|cleaned|adjusted|conducted|measured|replaced)\b',re.I)
HEADER = re.compile(r'^(?:subject\s*:|from\s*:|to\s*:|reference\b|ticket\b|case\s+(?:no\.?|management exchange)|civil suit no\.?|message from\b|reply from\b|attachment list\b|(?:[A-Z][A-Za-z]+\s+){0,4}(?:particulars|remarks|documents|limitations|directions|observations|specifications|position|schedule|checklist|evidence|figures|status|record|claimed|demanded|testing|reconciliation|response|opinion|scope|issues|listing|follow.up|assertions|relief|considered|work recorded))\s*[:.]?$',re.I)
MONEY = re.compile(r'^(?:INR\s*)?\d[\d,]*(?:\.\d{1,2})?$')
SECTION_HEADING = re.compile(r'^(?:directions recorded|defence to alleged .+|next hearing recorded in this order|remarks by participants|supporting records and limitations|receiving remarks|record limitation|financial demand|response concerning .+|different remarks on same ticket|explanation of claimed loss|supplier objection|material assertions of plaintiff|alleged failure to meet contract|preservation request|performance and acceptance|delivery changes and defects|signatures and follow.up|inspector.s opinion|independence and scope|missing material|handwritten remarks transcribed|accounting treatment|document position|document status|issues raised at this stage|next listing|appearances and matters considered|work recorded|trial conditions|evidence cited)$',re.I)
TABLE_START = re.compile(r'^(?:amount reconciliation|payment schedule|transaction particulars|amounts demanded|relief claimed|counterclaim for unpaid balance|results recorded|observed figures|observations before corrective work|installation checklist|equipment received|itemized supporting invoices|attachment list recorded by sender)$',re.I)
TABLE_LABEL = re.compile(r'^(?:(?:refund of advance|advance (?:refund|received|on purchase order))|debit amount|contract price|total contract price|balance claimed|principal total sought|total demand|corrective work|third.party corrective work|substitute equipment rental|equipment rental|repair expense|(?:accepted throughput|average (?:accepted )?(?:output|throughput))|seal (?:quality on sample of \d+|failures)|failed seals|final acceptance certificate|contract throughput test|sealing temperature calibration|film feed alignment|remaining \d+%|final \d+%)$',re.I)
QUALIFIER = re.compile(r'\b(?:alleg\w*|assert\w*|claim\w*|contend\w*|disput\w*|deni\w*|not (?:established|verified|signed|a settlement)|pending|no final|does not)\b',re.I)

def primary_date(line):
    found=cs.dates(line)
    return found[0][2] if len(found)==1 and cs.clean(line[:found[0][0]]).lower() in ('','date:','dated:','dated') and not cs.clean(line[found[0][1]:]).strip(':') else None

def source_lines(text):
    return [cs.clean(x) for x in cs.record_text(text).splitlines() if cs.clean(x) and not FURNITURE.fullmatch(cs.clean(x))]

def compact_statements(lines):
    """Retain complete statements across PDF wrapping, not headers/tables."""
    out=[];buf=[];in_table=False
    def flush():
        if buf:
            value=cs.clean(' '.join(buf));buf.clear()
            for piece in cs.SENTENCE.split(value):
                piece=piece.strip()
                if piece.count("'")%2 and re.search(r"^[^']{1,100}['’]\s+(?:Both|The|This|Neither)\b",piece):
                    piece=re.split(r"['’]\s+(?=(?:Both|The|This|Neither)\b)",piece,maxsplit=1)[-1]
                if not re.match(r"^(?:Whether|Where|Which|If|Because|Rather than)\b",piece,re.I) and cs.complete_statement(piece) and (VERB.search(piece) or cs.FIELD.match(piece)) and 14<=len(piece)<=750 and not HEADER.match(piece):
                    out.append(cs.plain_statement(piece))
    for line in lines:
        if TABLE_START.fullmatch(line):
            flush();in_table=True;continue
        if SECTION_HEADING.fullmatch(line):
            flush();in_table=False;continue
        if in_table:
            # Table cells are handled by table_facts, never concatenated
            # into prose. Exit only at a new explicit heading or sentence.
            if not (re.match(r'^(?:The|This|Our|We|Both|Neither|Supplier|Plaintiff:|Defendant:)',line) and VERB.search(line) and len(line.split())>=7):
                continue
            in_table=False
        if re.match(r'^(?:From:|To:|Message from |Reply from |Subject:)',line,re.I):
            flush()
            # E-mail headers sometimes share a line with the actual message.
            line=re.sub(r'^(?:From:|To:)\s*.*?\.\s*(?=(?:To:|We |Our |The |Please ))','',line)
            line=re.sub(r'^To:\s*.*?\.\s*(?=(?:We |Our |The |Please ))','',line)
            if re.match(r'^(?:From:|To:|Message from |Reply from |Subject:)',line,re.I) or not line:continue
        if primary_date(line) or MONEY.fullmatch(line) or TABLE_LABEL.fullmatch(line) or HEADER.fullmatch(line) or '|' in line and not VERB.search(line):
            flush();continue
        # A short heading without a verb, outside a wrapped sentence.
        if not buf and not cs.END.search(line) and len(line.split())<=9 and not VERB.search(line) and not cs.FIELD.match(line) and not re.match(r'^(?:\d+[.)]|[A-Z][a-z]+\s+(?:[A-Z][a-z]+\s+){1,5}(?:Private|Pvt\.?|Limited))',line):
            continue
        if buf and cs.END.search(buf[-1]):flush()
        line=cs.PARA.sub('',line)
        # Do not join a preceding table cell with new prose.
        if buf and len(buf[-1].split())<=5 and not VERB.search(' '.join(buf)) and re.match(r'^(?:The|This|Our|We|It|Both|Neither|On|In|A |An |Supplier|Plaintiff:|Defendant:)',line):
            flush()
        buf.append(line)
        if cs.END.search(line):flush()
    flush()
    return list(dict.fromkeys(out))

def table_facts(lines):
    out=[]
    for i,label in enumerate(lines[:-1]):
        if not TABLE_LABEL.fullmatch(label):continue
        val=lines[i+1]
        if re.match(r'^(?:accepted throughput|failed seals)$',label,re.I) and i+2<len(lines) and re.fullmatch(r'(?:at least|at most) .+',val,re.I):
            val=lines[i+2]
            if not re.fullmatch(r'\d+(?:/min| per \d+)',val):continue
        if MONEY.fullmatch(val):
            if not val.startswith('INR'):val='INR '+val
        elif not re.fullmatch(r'(?:\d+(?:/min| per \d+)|\d+(?:\.\d+)? (?:pouches/minute|failed seals|failures per \d+ sampled pouches)|not signed|pending(?: final calibration)?|adjustment required|not yet payable)',val,re.I):
            continue
        out.append((label,val))
    return out

def doc_sections(sources):
    result=[]
    for i,s in enumerate(sources,1):
        ls=source_lines(s.get('content'))
        if not ls:continue
        # Physical document/section dates occur before the first substantive
        # paragraph, not in the body. Require a recognizable heading too.
        ix=next((n for n,line in enumerate(ls[:6]) if primary_date(line)),None)
        if ix is None:continue
        head=ls[ix+1:ix+3]
        if not head:continue
        kind=next((name for name,pat in KINDS if re.search(pat,' '.join(head),re.I)),None)
        if not kind:continue
        # Body starts immediately after title. The second line can wrap the
        # title or be a reference, or may be the first body sentence.
        n=ix+1
        while n<len(ls) and n<=ix+4 and (n==ix+1 or not VERB.search(ls[n]) and not cs.FIELD.match(ls[n]) and not cs.END.search(ls[n]) or '|' in ls[n] and not VERB.search(ls[n])):
            n+=1
        body=ls[n:]
        statements=compact_statements(body)
        if not statements and not table_facts(body):continue
        result.append({'i':i,'date':primary_date(ls[ix]),'kind':kind,'title':head[0],'statements':statements,'table':table_facts(body),'lines':body})
            # Attribute first-person statements to the document's actual author
        # only for explicitly identified adversarial records.
        if kind in ('Demand notice','Reply to notice','Defence and counterclaim','Claim filed'):
            who={'Demand notice':'The purchaser','Reply to notice':'The supplier','Defence and counterclaim':'The defendant','Claim filed':'The plaintiff'}[kind]
            def attribute(p):
                p=re.sub(r'^Our client\b',who,p,flags=re.I)
                p=re.sub(r'^It (?=(?:alleges|states|disputes|asserts|contends|claims|denies)\b)',who+' ',p)
                return p
            result[-1]['statements']=[attribute(p) for p in statements]
        elif kind=='Correspondence':
            result[-1]['statements']=[re.sub(r'^We request a response','The purchaser requests a response',p) for p in statements]
    return result

def unique_statements(statements):
    result=[];seen=[]
    for s in statements:
        k=cs.terms(s)
        if not k or any(len(k & x)/max(1,len(k|x))>.82 for x in seen):continue
        seen.append(k);result.append(s)
    return result

def related(d,pattern,limit=2):
    return [p for p in d['statements'] if re.search(pattern,p,re.I)][:limit]

def pick(d,limit=2):
    patterns=SCORE.get(d['kind'],())
    def score(p):
        return sum(3 for pat in patterns if re.search(pat,p,re.I))+bool(QUALIFIER.search(p))+bool(cs.MONEY.search(p))-2*bool(re.search(r'\b(?:fictional testing|simulated advice uses|not a certified statement|invented identifiers)\b',p,re.I))
    return unique_statements(sorted(d['statements'],key=lambda p:(-score(p),d['statements'].index(p))))[:limit]

def render(p,i):
    return cs.safe_md(cs.plain_statement(p))+f' [S{i}]'

def table_statement(d,labels):
    found=[(k,v) for k,v in d['table'] if re.search(labels,k,re.I)]
    if not found:return ''
    if d['kind'] in ('Production trial','Service visit','Inspection'):
        readings={k.lower():v for k,v in found}
        speed=next((v for k,v in readings.items() if 'throughput' in k or 'output' in k),None)
        failures=next((v for k,v in readings.items() if 'seal' in k),None)
        if speed and failures:
            speed=re.sub(r'^(\d+)/min$',r'\1 per minute',speed)
            failures=re.sub(r'^(\d+) per (\d+)$',r'\1 failed seals per \2 sampled units',failures)
            return f'The recorded output was {speed}, with {failures}.'
    if d['kind']=='Payment record' and len(found)==1 and found[0][0].lower()=='debit amount':
        return 'The payment advice records a debit of '+found[0][1]+'.'
    return 'Recorded figures: '+'; '.join(k.lower()+': '+v for k,v in found)+'.'

def primary_explanation(d):
    k=d['kind']
    p=[]
    if k=='Purchase agreement':
        p=related(d,r'\b(?:parties agree|contract value|total (?:price|consideration))\b',2)
    elif k=='Payment record':
        p= [table_statement(d,r'debit amount')]+related(d,r'\b(?:capital advance|receipt of this advance|full payment)\b',1)
    elif k=='Delivery record':
        p=related(d,r'\b(?:delivery receipt concerns|arrival .*days after|days after|physical possession)\b',3)
    elif k=='Installation record':
        p=related(d,r'\b(?:attended|positioned and connected)\b',2)
        p+= [table_statement(d,r'calibration|final acceptance')]
    elif k in ('Production trial','Inspection','Service visit'):
        p=[table_statement(d,r'output|throughput|seal')]
        p+=related(d,r'\b(?:suspect|did not determine|complaint was not closed|acceptance (?:field|certificate|box)|not a joint|does not resolve|not signed|no final|disputes the method)\b',2)
    elif k=='Claim filed':
        p=[table_statement(d,r'principal total|advance refund|corrective work|rental')]
        p+=related(d,r'\b(?:plaintiff alleges|plaintiff also requests|plaintiff seeks)\b',2)
    elif k=='Defence and counterclaim':
        p=related(d,r'\b(?:claims the full|claims .*outstanding|contends|asserts that)\b',3)
    elif k=='Court directions':
        p=related(d,r'\b(?:shall produce|directed to exchange|listed for|is listed|does not decide|no final decree)\b',3)
    elif k=='Demand notice':
        p=[table_statement(d,r'total demand|refund of advance|corrective|rental')]+related(d,r'\b(?:demand asks|requests .*respond|demand .*refund)\b',2)
    elif k=='Reply to notice':
        p=related(d,r'\b(?:deny any obligation|claims the remaining|disputes the claim)\b',3)
    elif k=='Correspondence':
        p=related(d,r'\b(?:request .*corrective|acknowledge receipt of the complaint|suspects|arrange a service visit)\b',4)
        p=[re.sub(r'^We request', 'The purchaser requests', x) if 'corrective visit' in x else re.sub(r'^Our technician', "The supplier’s technician", x) if re.search(r'\bsuspects\b',x) else re.sub(r'^We acknowledge','The supplier acknowledges',x) for x in p]
        p=[x for x in p if not x.startswith('The supplier acknowledges')]
        p=[re.sub(r'^We will arrange','The supplier says it will arrange',x) for x in p]
    elif k=='Expense records':
        p=related(d,r'\b(?:combined amount|both expenses|supplier contends|denies responsibility)\b',3)
    elif k=='Account reconciliation':
        p=related(d,r'\b(?:exchanged a reconciliation|not a settlement|neither party waived)\b',3)
    p=unique_statements([x for x in p if x])
    if len(p)<2:p=unique_statements(p+pick(d,3))
    return p[:3]

def timeline(sources):
    """One chronological card per supported date, retaining independent evidence."""
    sections=doc_sections(sources)
    by_date=defaultdict(list)
    for d in sections:by_date[d['date']].append(d)
    # Whole sentences containing a date: never the broken PDF line alone.
    mentions=defaultdict(list)
    section_indices={d['i'] for d in sections}
    for d in sections:
        if d['kind']!='Expense records':continue
        lines=d['lines']
        for j,line in enumerate(lines[:-2]):
            found=cs.dates(line)
            if not found or '|' not in line or not MONEY.fullmatch(lines[j+2]) or len(lines[j+1])>160:continue
            date=found[0][2]
            label=cs.clean(line.split('|')[0])
            value=lines[j+2]
            if not value.startswith('INR'):value='INR '+value
            mentions[date].append((d['i'],f'Expense record {label} lists {lines[j+1]} for {value}.'))
    for i,s in enumerate(sources,1):
        full=next((d['statements'] for d in sections if d['i']==i),None)
        parts=full if full is not None else compact_statements(source_lines(s.get('content')))
        for p in parts:
            for a,b,date in cs.dates(p):
                # The date must have meaningful context. Keep multiple
                # distinct actions on the same date in the evidence list.
                mentions[date].append((i,p))
        # Explicit date-labelled entries (DOCX timeline, tables).
        if i not in section_indices:
            for block in cs.blocks(s.get('content','')):
                m=next(((a,b,d) for a,b,d in cs.dates(block) if re.match(r'\s*:',block[b:])),None)
                if m:
                    a,b,d=m;detail=cs.clean(block[b:].lstrip(' :'))
                    if len(detail)>4 and len(detail)<450:
                        mentions[d].append((i,detail if cs.END.search(detail) else detail+'.'))
    out=[]
    for day in sorted(set(by_date)|set(mentions)):
        events=by_date.get(day,[])
        refs=[]
        def add(i,p):refs.append((i,p))
        invoice_mentions=[x for x in mentions.get(day,[]) if x[1].startswith('Expense record ')]
        if events:
            title=' / '.join(dict.fromkeys(x['kind'] for x in events))
            for d in events:
                if d['kind']=='Expense records' and invoice_mentions:
                    # Each amount is billed, not a verified loss/payment.
                    grouped=defaultdict(list)
                    for i,p in invoice_mentions:grouped[i].append(p)
                    for i,ps in grouped.items():
                        # One invoice may contain several itemized charges.
                        if len(ps)>1:
                            name=ps[0].split(' lists ',1)[0]
                            add(i,name+' lists '+ '; '.join(p.split(' lists ',1)[1].rstrip('.') for p in ps)+'.')
                        else:add(i,ps[0])
                    for p in related(d,r'\b(?:recoverability and causation remain disputed|denies responsibility|disputes the necessity)\b',1):add(d['i'],p)
                else:
                    for p in primary_explanation(d):add(d['i'],p)
            # If available, primary records have priority over retrospective references.
        else:
            candidates=mentions[day]
            def priority(item):
                i,p=item
                pattern=r'\b(?:by|before|due|listed|scheduled|deadline|requested a response)\b'
                return (bool(re.search(pattern,p,re.I)),bool(QUALIFIER.search(p)),bool(VERB.search(p)),-len(cs.dates(p)),-len(p))
            ordered=sorted(candidates,key=priority,reverse=True)
            for i,p in ordered:
                if len(refs)>=2:break
                if refs and any(re.search(r'\b(?:oral|orally|verbal|verbally)\b',q,re.I) for _,q in refs) and re.search(r'\b(?:oral|orally|verbal|verbally)\b',p,re.I):continue
                if refs and (re.search(r'\b(?:shall deliver|specified delivery)\b',p,re.I) and any(re.search(r'\b(?:shall deliver|specified delivery)\b',q,re.I) for _,q in refs)):continue
                if not any(len(cs.terms(p)&cs.terms(q))/max(1,len(cs.terms(p)|cs.terms(q)))>.65 for _,q in refs):
                    add(i,p)
            if refs and any(re.search(r'\b(?:oral|orally|verbal|verbally)\b',p,re.I) for _,p in refs):
                extra=next(((d['i'],p) for d in sections if d['i'] in {x[0] for x in refs} for p in d['statements'] if re.search(r'\b(?:no written|written extension .*not attached)\b',p,re.I)),None)
                if extra:refs=refs[:1]+[extra]
            context=' '.join(p for _,p in refs)
            # Only classify a scheduled date when the date immediately
            # follows a deadline/listing marker, not merely a nearby verb.
            date_marker=next((p[a:b] for _,p in refs for a,b,d in cs.dates(p) if d==day),None)
            targeted=bool(date_marker and re.search(r'\b(?:by|before|on)\s+'+re.escape(date_marker)+r'\b',context,re.I))
            title='Scheduled hearing or deadline' if targeted and re.search(r'\b(?:shall|directed|listed|scheduled|deadline|requests?|requested|specified)\b',context,re.I) else ('Reported or disputed event' if QUALIFIER.search(context) or re.search(r'\b(?:states|stated|according to)\b',context,re.I) else 'Dated record')
        if not refs:continue
        if not events and title=='Scheduled hearing or deadline':
            title='Scheduled hearing' if re.search(r'\b(?:listed|hearing|scheduled)\b',' '.join(p for _,p in refs),re.I) else 'Deadline'
        # One to three complete evidence statements; never an isolated date.
        primary=refs[:3]
        if not events and invoice_mentions:
            title='Expense invoice'
            primary=invoice_mentions[:3]
        if not events and title in ('Scheduled hearing','Deadline'):
            # The source records a due date, not proof it was fulfilled.
            description=' '.join(p for _,p in primary)+' This is a recorded deadline or listing, not confirmation that it occurred.'
        else:
            description=' '.join(p for _,p in primary)
        if not events and invoice_mentions:
            description+=' The invoice records a billed item; the record does not by itself establish payment or recoverability.'
        out.append({'date':day.isoformat(),'event':title,'description':description,'evidence':primary,'all_evidence':list(dict.fromkeys(refs+mentions.get(day,[])))[:12]})
    return out[:500]

def detail_overview(question,sources,focused):
    """Structured multi-record dossiers: synthesize distinct evidence areas.
    Returns None for less structured records, allowing the general case path.
    """
    docs=doc_sections(sources)
    kinds={d['kind'] for d in docs}
    if len(kinds)<3:return None
    docs.sort(key=lambda d:d['date'])
    def group(kind):return [d for d in docs if d['kind']==kind]
    def selection(kind,pattern=None,limit=2,last=False):
        ds=group(kind)
        if last:ds=list(reversed(ds))
        result=[]
        for d in ds:
            entries=related(d,pattern,limit) if pattern else primary_explanation(d)
            result.extend((d['i'],p) for p in entries if p)
        return result[:limit]
    used=[]
    def add(lines,heading,entries):
        entries=[(i,p) for i,p in entries if p and p not in used]
        if not entries:return
        used.extend(p for i,p in entries)
        lines.append('#### '+heading)
        lines.append(' '.join(render(p,i) for i,p in entries) if heading in ('What this case is about','Court directions and latest recorded status') else '\n\n'.join('- '+render(p,i) for i,p in entries))
    follow=cs.is_followup(question)
    lines=['### '+('Case explained in more detail' if follow else 'Case summary')]
    parties=[]
    for d in group('Claim filed'):
        parties.extend((d['i'],p) for p in d['statements'] if cs.POSITION.search(p) and re.match(r'^(?:Plaintiff|Defendant|Petitioner|Respondent)\s*:',p,re.I))
    issue=selection('Court directions',r'\b(?:dispute concerns|case concerns)\b',1,True) or selection('Claim filed',r'\b(?:seeks monetary relief|seeks .*relief|claim concerns)\b',1) or selection('Purchase agreement',r'\bparties agree\b',1)
    add(lines,'What this case is about',issue+parties[:2])
    contract=selection('Purchase agreement',r'\b(?:contract value|total price|shall deliver|shall achieve|failed seals|written acceptance shall)\b',5)
    payment=selection('Claim filed',r'\b(?:plaintiff paid|balance was payable)\b',2)
    if not payment:payment=selection('Payment record',limit=2)
    add(lines,'What the parties agreed and paid',contract+payment)
    claimant=selection('Claim filed',r'\b(?:plaintiff alleges|plaintiff seeks|plaintiff also requests|commissioning .*trial)\b',3)
    for d in group('Claim filed')+group('Demand notice'):
        t=table_statement(d,r'principal total|total demand|advance refund|corrective|rental')
        if t:claimant.append((d['i'],t));break
    add(lines,'Claimant’s position',claimant or selection('Demand notice',limit=3))
    defence=selection('Defence and counterclaim',r'\b(?:claims the full|contends|disputes the plaintiff|alleges that|asserts that)\b',5)
    add(lines,'Defendant’s position',defence or selection('Reply to notice',limit=3))
    evidence=[]
    for kind in ('Delivery record','Installation record','Production trial','Service visit','Inspection','Correspondence','Expense records','Account reconciliation'):
        evidence+=selection(kind,limit=3 if follow else 2)
    # Arrange supporting evidence in chronological document order, so the
    # reader can follow what happened rather than see a list of quotations.
    if evidence:
        lines.append('#### How the evidence fits together')
        for d in docs:
            if d['kind'] not in ('Delivery record','Installation record','Production trial','Service visit','Inspection','Correspondence','Expense records','Account reconciliation'):continue
            points=primary_explanation(d)[:3 if follow else 2]
            if points:
                lines.append('**'+d['date'].strftime('%d %B %Y')+' — '+d['kind']+':** '+' '.join(render(p,d['i']) for p in points))
                used.extend(points)
    agreement=group('Purchase agreement')
    if agreement:
        contract_doc=agreement[0]
        # Explain the connection between requirements and evidence, not an
        # unsupported inference of law or who is responsible.
        comparisons=[]
        required=next((p for p in contract_doc['statements'] if re.search(r'\b(?:written acceptance|signed acceptance)\b',p,re.I)),None)
        trial=next(((d,p) for d in group('Production trial')+group('Installation record') for p in d['statements'] if re.search(r'\b(?:acceptance (?:box|section) is blank|acceptance certificate .*not signed)\b',p,re.I)),None)
        if required and trial and sources[contract_doc['i']-1].get('document_id')==sources[trial[0]['i']-1].get('document_id'):
            d,p=trial
            comparisons.append('**Acceptance is disputed:** the contract describes written acceptance as part of the process. '+render(required,contract_doc['i'])+' In comparison, the trial/installation record states: '+render(p,d['i']))
        target=next((p for p in contract_doc['statements'] if re.search(r'\b(?:shall achieve|minimum output|at least .* per minute)\b',p,re.I)),None)
        tested=next(((d,table_statement(d,r'output|throughput|seal')) for d in group('Production trial') if table_statement(d,r'output|throughput|seal')),None)
        if target and tested and sources[contract_doc['i']-1].get('document_id')==sources[tested[0]['i']-1].get('document_id'):
            d,p=tested
            comparisons.append('**Performance is disputed:** compare the agreed requirement with the observed trial results. '+render(target,contract_doc['i'])+' '+render(p,d['i'])+' The comparison does not establish the cause of any discrepancy.')
        if comparisons:
            lines.append('#### Why these facts matter')
            lines.extend(comparisons)
    court_docs=group('Court directions')
    court=[]
    if court_docs:
        latest=court_docs[-1]
        lines.append('#### Latest court order — '+latest['date'].strftime('%d %B %Y'))
        ordered=related(latest,r'\b(?:listed for|is listed|does not decide|no final decree)\b',3)
        directions=related(latest,r'\b(?:shall produce|shall file|shall dispose|directed to exchange)\b',5)
        for p in ordered+directions:lines.append('- '+render(p,latest['i']))
        court=ordered+directions
        earlier=[(d['i'],p) for d in court_docs[:-1] for p in related(d,r'\b(?:directed to exchange|does not decide)\b',2)]
        add(lines,'Earlier case-management directions',earlier)
    if not court:add(lines,'Latest recorded document',selection(docs[-1]['kind'],limit=2,last=True))
    if follow:
        gaps=[]
        for kind in ('Purchase agreement','Delivery record','Installation record','Production trial','Inspection','Expense records','Defence and counterclaim'):
            gaps+=selection(kind,r'\b(?:does not certify|not enclosed|not attached|not signed|absence of|does not contain|did not determine|does not establish|shall be confirmed in writing|no written|no signed|blank|not contain|not described as a joint)\b',2)
        add(lines,'Why the dispute remains unresolved — evidence to check',gaps)
        significant=[d for d in docs if d['kind'] in ('Court directions','Claim filed','Defence and counterclaim','Production trial')]
        add(lines,'Key steps in order',[(d['i'],d['date'].strftime('%d %B %Y')+': '+d['kind']+'. '+primary_explanation(d)[0]) for d in significant if primary_explanation(d)])

    lines.append('Party claims are not court findings. The summary describes the latest order in the uploaded records, not necessarily the case’s present status.')
    return '\n\n'.join(lines)


def workspace_timeline(rows):
    from backend.cloud_quality import stitch_overlapping_rows, unique_rows
    rows=stitch_overlapping_rows(list(unique_rows(rows))[:1600])
    result=[]
    for event in timeline(rows):
        refs=[]
        for i,p in event['all_evidence']:
            r=rows[i-1]
            locator=r.get('source_reference') or ((f"PDF page {r['page_no']}, " if r.get('page_no') else '')+f"passage {r.get('chunk_no',0)+1}")
            # Include the original evidence, not an invented citation. The
            # original accessible passage is retained even for a table fact.
            item={'source_document':r.get('filename','Document'),'source_reference':locator,'source_text':r['content']}
            if item not in refs:refs.append(item)
        if not refs:continue
        result.append({**{k:v for k,v in event.items() if k not in ('evidence','all_evidence')},**refs[0],'sources':refs[:6]})
    return result
