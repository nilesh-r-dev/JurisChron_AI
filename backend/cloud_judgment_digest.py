"""Grounded summaries for numbered court judgments, with explicit case scope.

This module deliberately uses only the selected, owned evidence rows. It does
not call a provider, infer missing holdings, or combine different documents.
"""
import re
from collections import defaultdict
from backend import cloud_case_summary as cs

HEADER = re.compile(r'\b(?:IN THE (?:SUPREME|HIGH|DISTRICT|SESSION[S]?) COURT|HIGH COURT OF)\b', re.I)
FORMAL = re.compile(r'\b(?:J\s*U\s*D\s*G\s*M\s*E\s*N\s*T|CIVIL APPELLATE JURISDICTION|CRIMINAL APPELLATE JURISDICTION|(?:CIVIL|CRIMINAL) APPEAL NO)\b', re.I)
NUMBERED = re.compile(r'(?m)^\s*(\d{1,3}(?:\.\d+)?)\.\s+(?=[A-Z“\"])')
CITATION_CASE = re.compile(r'\b(?:v\.?|vs\.?)\s+[A-Z]',re.I)
PRECEDENT = re.compile(r'^(?:This (?:Court|court) in\b|In (?:the case of )?.{2,180}\b(?:v\.?|vs\.?)\s+|The (?:above|aforesaid|earlier|said) (?:decision|judgment|case|ruling)|[“\"]\s*\d+\.|The (?:material|relevant) portion of (?:the|that) (?:Court|court))', re.I)
DECISION = re.compile(r'\b(?:appeal|petition|revision|suit|application|plea|request)\b.{0,120}?\b(?:is|are|was|were|stands?|be|came to be)\s+(?:hereby\s+|accordingly\s+)?(?:allowed|dismissed|disposed of|rejected)\b|\b(?:impugned\s+(?:judgment|order)|(?:judgment|order) (?:of|passed by)\b.{0,200})\b.{0,90}\b(?:set aside|quashed|restored|affirmed|upheld)\b|\b(?:suit|case|matter)\s+is\s+(?:ordered|directed)\s+to\s+(?:proceed|be remanded)\b',re.I)
FINAL = re.compile(r'\b(?:appeal|revision|petition|suit)\s+(?:is|stands?)\s+(?:hereby\s+|accordingly\s+)?(?:allowed|dismissed|disposed of|rejected)\b|\b(?:impugned\s+(?:judgment|order))\b.{0,130}\b(?:set aside|quashed|affirmed|upheld)\b|\b(?:suit|case|matter)\s+is\s+(?:ordered|directed)\s+to\s+(?:proceed|be remanded)\b',re.I)
OPEN = re.compile(r'\b(?:filed|instituted|brought)\b.{0,200}\b(?:seeking|claiming|for declaration|asking|for possession|for recovery|challenging)\b',re.I)
CLAIM = re.compile(r'\b(?:claimed (?:himself |herself )?to be|claims? that|alleges? that|contends? that|denied that|disput(?:ed|es) that|set up an exclusive claim|relied on (?:the|a) will)\b',re.I)
EVIDENCE = re.compile(r'\b(?:affidavits?|certificates?|documentary evidence|documents?|written evidence|receipts?|exhibits?)\b',re.I)
LOWER_ORDER = re.compile(r'\b(?:trial court|trial judge|high court|civil judge|district court)\b',re.I)
REASON = re.compile(r'\b(?:we (?:feel|find|hold|consider|are of the view)|our (?:considered )?(?:opinion|view)|in the present case|in this case|forcing him|forcing her|would impinge|cannot compel|need not be ordered)\b',re.I)
SCOPE = re.compile(r'\b(?:suit|case|matter)\s+is\s+(?:ordered|directed)\s+to\s+proceed\b',re.I)


def formal_header(text):
    return bool(HEADER.search(text[:1800]) and FORMAL.search(text[:2400]))


def _last_chunk(row):
    # Same-page exact-overlap stitches already have an accurate range label.
    m=re.search(r'Passages\s+\d+[–-](\d+)',str(row.get('source_reference','')))
    return int(m.group(1))-1 if m else row.get('chunk_no')


def _clean_page(text):
    text=re.sub(r'(?im)^\s*Page\s+\d+\s+of\s+\d+\s*$', '',str(text or ''))
    text=re.sub(r'(?im)^\s*\d+\s*\d{4}\s*\(\d+\)\s*(?:SCC|AIR)[^\n]*$', '',text)
    text=re.sub(r'(?<=[a-z])\.(?=[A-Z][a-z]{2,}\s)', '. ',text)
    # Signature and place/date furniture after the judgment must not swallow
    # its last complete sentence during sentence segmentation.
    text=re.split(r'(?m)^\s*(?:[…._]{3,}\s*J\.?|\[?(?:JUSTICE|JUDGE)\]?\s*[:])',text,maxsplit=1)[0]
    return text.strip()


def _paragraphs(group):
    """Join only consecutive whole-page passages in the same indexed document.
    Missing pages are a hard boundary. Every returned span retains its refs.
    """
    runs=[]; parts=[]; refs=[]; previous=None; offset=0
    def finish():
        nonlocal parts,refs,offset
        if parts:runs.append(('\n'.join(parts),refs))
        parts=[];refs=[];offset=0
    for i,row in sorted(group,key=lambda v:cs.source_position(v[1],v[0])):
        text=_clean_page(row.get('content'))
        if not text:continue
        adjacent=bool(previous and isinstance(_last_chunk(previous),int) and
                      row.get('chunk_no')==_last_chunk(previous)+1 and
                      isinstance(previous.get('page_no'),int) and
                      row.get('page_no')==previous['page_no']+1 and
                      row.get('window_start',1)==1 and previous.get('window_start',1)==1 and
                      len(previous.get('content',''))<3000)
        if not adjacent:finish()
        if parts:offset+=1
        refs.append((offset,offset+len(text),i));parts.append(text);offset+=len(text)
        previous=row
    finish()
    for text,refs in runs:
        marks=list(NUMBERED.finditer(text))
        spans=[]
        if marks and marks[0].start()>0:spans.append((0,marks[0].start(),None))
        for n,m in enumerate(marks):spans.append((m.end(),marks[n+1].start() if n+1<len(marks) else len(text),m.group(1)))
        if not marks:spans=[(0,len(text),None)]
        for a,b,num in spans:
            body=text[a:b].strip()
            if not body:continue
            ids=tuple(i for x,y,i in refs if x<b and y>a)
            yield num,body,ids


def _precedent(body):
    b=cs.clean(body)
    if PRECEDENT.search(b):
        # "In this case" is current scope, not a cited case caption.
        return not re.match(r'^In (?:the present|this|the instant) case\b',b,re.I)
    if CITATION_CASE.search(b[:220]) and re.search(r'\b(?:in|decision|judgment|case|observed|held|considered|declared)\b',b[:220],re.I):return True
    return False


def _simplify(text):
    p=cs.plain_statement(text)
    # Shorten a few unambiguous procedural constructions without replacing
    # the party's assertions or the substance of an order.
    m=re.fullmatch(r'Since the (plaintiff|appellant) had refused to give the DNA sample, the view taken was that the Court cannot force the (?:plaintiff|appellant) to provide DNA sample and accordingly the defendants[’\'] application came to be dismissed by the order dated ([\d./-]+) by the learned Trial Judge\.',p,re.I)
    if m:return f'The trial court dismissed the defendants’ request for a DNA test on {m.group(2)}, holding that the {m.group(1).lower()} could not be forced to provide a sample.'
    if re.match(r'^The plea for conducting the DNA test on the plaintiff was accordingly allowed by interfering with the contrary view taken by the trial Court\.$',p,re.I):
        return 'The higher court allowed the request for the DNA test, overturning the trial court’s decision.'
    if re.match(r'^Seen from this perspective, the impugned judgment merits interference and is set aside\.$',p,re.I):
        return 'The court set aside the challenged judgment.'
    if re.match(r'^In consequence thereof, the order passed by the learned Trial Court on [\d./-]+ is restored\.$',p,re.I):
        return re.sub(r'^In consequence thereof, the order passed by the learned Trial Court on (.+) is restored\.$',r'The trial court’s order of \g<1> was restored.',p,flags=re.I)

    substitutions=(
        (r'\badduced\b','presented'),(r'\badduce\b','present'),(r'\badducing\b','presenting'),(r'\bevidence was already led\b','evidence had already been presented'),
        (r'\bled evidence\b','presented evidence'),(r'\blay their evidence\b','present their evidence'),
        (r'\bon closure of the plaintiff[’\']s evidence\b','after the plaintiff finished presenting evidence'),
        (r'\bthe learned (?:Trial Judge|Judge)\b','the trial judge'),
        (r'\bthe learned judge\b','the judge'),(r'\baggrieved\b','dissatisfied'),
        (r'\bthe view taken was that\b','the court held that'),
        (r'\bthe defendants[’\'] application came to be dismissed\b','the court dismissed the defendants’ request'),
        (r'\bthe plea for conducting the DNA test on the plaintiff\b','the request for a DNA test of the plaintiff'),
        (r'\bimpugned judgment\b','challenged judgment'),(r'\bimpinge on\b','interfere with'),
        (r'\bthe appeal stands allowed\b','the appeal was allowed'),
        (r'\bLeaving the parties to bear their respective cost\b','with each party paying its own costs'),
        (r'\bleaving the parties to bear their respective cost\b','with each party paying its own costs'),
        (r'\bthe suit is ordered to proceed accordingly\b','the original lawsuit was ordered to continue'),
        (r'\bis set aside\b','was set aside'),(r'\bis restored\b','was restored'),
        (r'\bthe late\s+the late\b','the late'),(r'\bdouble\s+-\s*edged\b','double-edged'),
        (r'\bthe onus is on\b','the responsibility is on'),(r'\bonus is on\b','the responsibility is on'),
        (r'\bthe test of eminent need is not satisfied\b','a sufficiently strong need for the test was not shown'),
    )
    for pattern,word in substitutions:p=re.sub(pattern,word,p,flags=re.I)
    return p[:1].upper()+p[1:]


def _fmt(p,ids):
    return cs.safe_md(_simplify(p))+' '+ ' '.join(f'[S{i}]' for i in ids)


def digest(question,sources,focus):
    """Summarize each recognizable judgment separately from other files."""
    groups=defaultdict(list)
    for i,row in enumerate(sources,1):
        if not row.get('document_id'):return None
        groups[str(row['document_id'])].append((i,row))
    judgments=[g for g in groups.values() if any(formal_header(row.get('content','')) for _,row in g)]
    if not judgments:return None
    if len(groups)==1:
        return _single_digest(question,judgments[0],focus) or 'The retrieved judgment does not contain enough clearly identified opening facts to summarize it reliably. Try asking about a specific paragraph or re-indexing the complete judgment.'
    lines=['### Case documents']
    other=[]
    for group in groups.values():
        if group not in judgments:
            other.extend(group)
            continue
        name=group[0][1].get('filename') or 'Court judgment'
        lines.append('### '+cs.safe_md(str(name)))
        answer=_single_digest(question,group,focus)
        lines.append(answer or 'The retrieved judgment does not contain enough clearly identified opening facts to summarize it reliably.')
    if other:
        lines.append('### Other case records')
        # Ordinary case evidence is summarized separately. Remap its original
        # citation indexes so each displayed [S#] still points to the right file.
        answer=cs.summarize(question,[row for _,row in other],focus)
        answer=re.sub(r'(?<!\\)\[S(\d+)\]',lambda m: f'[S{other[int(m.group(1))-1][0]}]' if 1<=int(m.group(1))<=len(other) else m.group(),answer)
        lines.append(answer)
    return '\n\n'.join(lines)


def scoped_judgment_records(group):
    """Separate current-judgment passages from cited cases; retain source indexes."""
    paragraphs=list(_paragraphs(group))
    last_row=max(group,key=lambda v:cs.source_position(v[1],v[0]))[1]
    last_text=last_row.get('content','')
    end_marker=bool(re.search(r'(?im)\bPage\s+(\d+)\s+of\s+\1\b|^[.…_]{3,}\s*J\.?',last_text))

    records=[];decisions=[];precedent_scope=False
    for j,(num,body,ids) in enumerate(paragraphs):
        if _precedent(body):precedent_scope=True;continue
        # A numbered continuation of a quoted precedent is not a new case fact.
        # Reset only on an explicit current-case signal, or an actual operative
        # order near the end of the document, not on an isolated "plaintiff".
        current=bool(re.search(r'\b(?:in the present case|in this case|in the yet to be decided suit|the plaintiff here|the appellant \(plaintiff\) as noted earlier|the appellant as noted earlier|with the above order|in consequence thereof)\b',body,re.I))
        if precedent_scope and not current:continue
        if current:precedent_scope=False
        for p in cs.sentences(body):
            if p.startswith(('“','"')):continue
            if re.search(r'\b(?:in that case|in the cited case|in those circumstances)\b',p,re.I):continue
            if len(p)>900:continue
            records.append((j,p,ids))
            # Reserve operative language from the actual end of the judgment.
            if FINAL.search(p) and (current or (end_marker and j>=max(0,len(paragraphs)-4))) and not re.search(r'\b(?:the|a) (?:trial|high|district) court (?:had |has )?(?:allowed|dismissed|disposed)\b',p,re.I):
                decisions.append((j,p,ids))
    return records,decisions


def _single_digest(question,group,focus):
    records,decisions=scoped_judgment_records(group)
    if not records:return None
    opening=next((r for r in records if OPEN.search(r[1]) and cs.POSITION.search(r[1])),None)
    if not opening:return None
    first=opening[0]; early=[r for r in records if r[0] in (first,first+1)]
    claims=[r for r in early if CLAIM.search(r[1]) and r!=opening]
    # Prefer the plaintiff's account, then the opposing account; include the
    # basis of the opposing claim only when it is clearly in the opening facts.
    primary=next((r for r in claims if re.search(r'\bclaimed (?:himself |herself )?to be\b|\b(?:plaintiff|appellant) claims? that\b',r[1],re.I)),None)
    denial=next((r for r in claims if re.search(r'\bdenied that|disput(?:ed|es) that\b',r[1],re.I)),None)
    basis=next((r for r in claims if re.search(r'\bexclusive claim|will\b',r[1],re.I) and r!=denial),None)
    # Ensure the user's short follow-up yields a shorter explanation, not the
    # identical full sectioned summary.
    short=cs.is_followup(question) and bool(cs.OVERVIEW.search(focus))
    outcome_only=bool(re.search(r'\b(?:final (?:judgment|decision|verdict|order|outcome|ruling)|who won|what (?:did the court decide|was the (?:decision|judgment|outcome|ruling|result)))\b',focus,re.I))
    lines=['### Court decision' if outcome_only else ('### In simple terms' if short else '### Case summary')]
    used=set()
    def add(r):
        if r and r[1] not in used:
            lines.append('- '+_fmt(r[1],r[2]));used.add(r[1])
    if not outcome_only:
        if not short:lines.append('#### What is the dispute?')
        add(opening);add(primary);add(denial);add(basis if not short else None)
    if not short and not outcome_only:
        final_paragraphs={r[0] for r in decisions}
        procedure=[r for r in records if LOWER_ORDER.search(r[1]) and DECISION.search(r[1]) and r[0] not in final_paragraphs]
        if procedure:
            lines.append('#### What happened in the lower courts?')
            for r in procedure[:3]:
                if re.search(r'\btrial Court\b',r[1],re.I):
                    earlier=next((x for x in records if x[0]==r[0] and re.search(r'\bmoved the High Court\b',x[1],re.I)),None)
                    if earlier:add(earlier)
                add(r)
        evidence=[r for r in records if EVIDENCE.search(r[1]) and re.search(r'\b(?:plaintiff|appellant)\b',r[1],re.I) and re.search(r'\b(?:sworn|filed|produced|presented|adduced|brought|placed|led)\b',r[1],re.I)]
        if evidence:
            lines.append('#### Evidence considered')
            certificates=[r for r in evidence if re.search(r'\bcertificates?\b',r[1],re.I)]
            for r in (certificates[:1]+[r for r in evidence if r not in certificates][:1]) if certificates else evidence[:2]:add(r)
        reasons=[r for r in records if REASON.search(r[1]) and re.search(r'\b(?:privacy|personal liberty|burden|need|evidence|proportionality)\b',r[1],re.I)]
        # Prefer statements from the court's final analysis of this case.
        if reasons:
            lines.append('#### Why the court decided this way')
            for r in reasons[-2:]:add(r)
    if decisions:
        lines.append('#### Court’s final order')
        # Include adjacent restoration/continuation statements as part of the
        # same operative paragraph; cite the precise page spans for each one.
        dparas={r[0] for r in decisions}
        final_records=[r for r in records if r[0] in dparas and (r in decisions or DECISION.search(r[1]))]
        if short:
            compact=[r for r in final_records if re.search(r'\b(?:restored|set aside|ordered to proceed)\b',r[1],re.I)]
            final_records=compact or final_records
        for r in final_records:add(r)
        refs=next((r[2] for r in decisions if SCOPE.search(r[1])),None)
        if refs:lines.append('The underlying lawsuit was left to continue; this order does not establish its final outcome. '+' '.join(f'[S{i}]' for i in refs))
    else:
        lines.append('The available passages do not establish an operative final order in this judgment.')
    lines.append('The parties’ claims are distinct from the court’s findings.')
    return '\n\n'.join(lines)
