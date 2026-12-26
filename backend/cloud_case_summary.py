"""Private, extractive case answers. Never calls a model, network service or DB.
Every displayed claim is a bounded quotation from the caller's retrieved chunks.
"""
from datetime import date
import re

MONTHS = dict(zip("january february march april may june july august september october november december".split(), range(1, 13)))
MONTH_PATTERN = '|'.join(MONTHS) + '|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec'
DATE_RE = re.compile(r'(?<!\d)(\d{1,2})[\s./-]+(' + MONTH_PATTERN + r')[\s,./-]+((?:19|20)\d{2})(?!\d)', re.I)
NUM_DATE_RE = re.compile(r'(?<!\d)(\d{1,2})[/-](\d{1,2})[/-]((?:19|20)\d{2})(?!\d)')
ISO_RE = re.compile(r'(?<!\d)((?:19|20)\d{2})-(\d{2})-(\d{2})(?!\d)')
OVERVIEW = re.compile(r'\b(?:summa(?:rize|rise|ry)|overview|what happened|what is this case|case details|case position|case status|explain (?:this|my|the) case)\b',re.I)
TIMELINE = re.compile(r'\b(?:timeline|chronology|chronological|sequence of events|dates of events)\b',re.I)
SIMPLE = re.compile(r"\b(?:simple (?:way|words|language)|simpler|simplify|easy (?:way|words|language)|can't understand|cannot understand|cant understand|don't understand|dont understand)\b",re.I)
FOLLOWUP = re.compile(r"^\s*(?:(?:i\s+)?(?:can'?t|cannot|don'?t|do not)\s+understand(?:[, .]|\s)+)?(?:please\s+)?(?:explain|tell me|make|summarize|summarise|simplify|describe)?\s*(?:it|that|this|the above|above|the previous answer|previous answer|more)?\s*(?:in\s+)?(?:more\s+)?(?:simple(?:r)?(?:\s+(?:way|words|language))?|easy(?:\s+(?:way|words|language))?|again|more|further|in detail|detail)?[.!?\s]*$",re.I)
STOP=set("a an the and or is are was were this that these those it its in of for to on at by with as from my case document documents what which who when why how explain tell please happened happen day date timeline chronology generate make create simple words way language understand summary summarize summarise overview about information details detail give me can could should there did does do not".split())
KEY = re.compile(r'\b(?:disput\w*|alleg\w*|claim\w*|pending|hearing|settlement|finding|award|invoice|payment|contract|agreement|inspect\w*|deliver\w*|trial|acceptance|evidence|petition\w*|respondent|order|judgment|filed|amount|loss|liability|Rs\.?|INR)\b',re.I)
STATUS = re.compile(r'\b(?:remains pending|case is pending|next hearing|no final (?:finding|order|judgment)|no signed settlement|no final finding|no final acceptance|not an award|no final conclusion|case remains)\b',re.I)
SENTENCE = re.compile(r'(?<!Pvt\.)(?<!Ltd\.)(?<!Mr\.)(?<!Mrs\.)(?<!Dr\.)(?<!No\.)(?<!Rs\.)(?<=[.!?])\s+(?=[A-Z0-9])')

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
    return bool(q and (FOLLOWUP.fullmatch(q) or re.fullmatch(r'(?:why|how|why is that|(?:please )?(?:explain|describe|tell me) (?:in (?:more )?detail(?:s)?|clearly|exactly)(?: what happen(?:ed|s)?(?: exact(?:ly)?)?)?|(?:please )?(?:explain|tell me|describe) what (?:exactly )?happen(?:ed|s)?(?: (?:exact(?:ly)?|in detail|on that day))?|what exactly happen(?:ed|s)?|what happen(?:ed|s)?(?: on that day| exactly)|what does (?:that|it|this) mean|explain more|tell me more|more details|i (?:can\x27t|cannot|cant|don\x27t|dont) understand)[?! .]*',q,re.I)))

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
    clipped=text[:size].rsplit(' ',1)[0]
    return clipped.rstrip(' ,;:')+'…'

def safe_md(text):
    # Escape source markup, including pretend citation labels, not our own [S#].
    return re.sub(r'([\\`*_\[\]<>])',r'\\\1',text)

def format_piece(text, i, size=310):
    return safe_md(trim(text,size))+f' [S{i}]'

def sentences(text):
    return [x.strip() for x in SENTENCE.split(clean(text)) if len(x.strip())>=25]

def complete_text(text):
    # A source chunk can end mid-word. Preserve only complete sentences in
    # that situation, or indicate clearly that the excerpt is incomplete.
    text=clean(text)
    if not text or text[-1] in '.!?…':return text
    complete=[x for x in SENTENCE.split(text) if x.endswith(('.', '!', '?'))]
    if complete:return ' '.join(complete)
    prefix=text.rsplit(' ',1)[0] if ' ' in text else ''
    return prefix.rstrip(',;:')+'…' if prefix else ''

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
        body=clean(source.get('content'))
        # Explicit date-heading blocks (not every mention of a date in a sentence).
        marks=[(a,b,d) for a,b,d in dates(body) if re.match(r'\s*:',body[b:])]
        for n,(a,b,d) in enumerate(marks):
            part=body[b:marks[n+1][0] if n+1<len(marks) else len(body)].lstrip(' :')
            part=complete_text(part)
            chunks=sentences(part)
            # Prefer first complete sentence, retaining speaker/claim qualifiers.
            if chunks:
                first=chunks[0]
                if len(first)<120 and len(chunks)>1 and len(first)+len(chunks[1])<=380:
                    first+=' '+chunks[1]
            else:first=part
            if len(first)>=15:
                out.append((d,i,trim(first,340),part))
        # Other formats: cite full sentence containing an explicit date, no
        # assumption that this is a court finding or actual occurrence.
        if not marks:
            for part in sentences(body):
                found=dates(part)
                if found and KEY.search(part):
                    for _,_,d in found[:2]:
                        out.append((d,i,trim(part,340),part))
    seen=set();result=[]
    for x in sorted(out,key=lambda e:(e[0],e[1])):
        # Preserve distinct versions on the same date; remove only duplicates.
        k=(x[0],clean(x[2]).casefold())
        if k not in seen:
            seen.add(k);result.append(x)
    return result

def candidates(sources):
    out=[];seen=set()
    for i,source in enumerate(sources,1):
        for pos,part in enumerate(sentences(complete_text(source.get('content','')))):
            k=part.casefold()
            if k in seen or re.fullmatch(r'(?:page \d+ of \d+|testing only.*)',part,re.I):continue
            seen.add(k)
            out.append((i,pos,part))
    return out

def rank(items, query):
    keywords=terms(query)
    return sorted(items,key=lambda p:(-len(terms(p[2])&keywords),-len(KEY.findall(p[2])),p[0],p[1]))

def summarize(question,sources,focused=None):
    if not sources:
        return 'No matching indexed passage was found. Try a specific date, document name or issue, or index the missing document.'
    focus_q=focused or question
    txt=question+' '+focus_q
    highlights=requested_dates(focus_q) or requested_dates(question)
    chronology=bool(TIMELINE.search(txt))
    overview=bool(OVERVIEW.search(txt) or SIMPLE.search(question) or is_followup(question))
    events=extract_events(sources)
    items=candidates(sources)
    lines=[]
    if highlights:
        lines.append('### What the records say about '+', '.join(d.strftime('%d %B %Y') for d in highlights))
        matched=[x for x in events if x[0] in highlights]
        if matched:
            for d,i,short,full in matched[:6]:
                # Select additional sentences within that exact dated block,
                # without treating its author\'s statement as an established fact.
                lines.append('- '+format_piece(full,i,630))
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
                    lines.append('- '+format_piece(part,i,530))
        else:
            matching=[p for p in items if set(requested_dates(p[2]))&set(highlights)]
            if matching:
                lines.extend('- '+format_piece(p[2],p[0],420) for p in matching[:5])
            else:
                lines.append('No retrieved passage explicitly matches that date.')
    if chronology:
        lines.append('### Timeline from the retrieved records')
        if events:
            for d,i,short,full in events[:16]:
                lines.append('- **'+d.strftime('%d %B %Y')+':** '+format_piece(short,i))
        else:
            lines.append('No explicit dated event was identified in the retrieved passages.')
    elif overview and not highlights:
        lines.append('### Case summary')
        # A concise evidence-based overview, rather than repeated full pages.
        party=parties(sources)
        if party:lines.append('- '+format_piece(party[1],party[0],350))
        if events:
            chosen=events
            limit=5 if SIMPLE.search(question) or is_followup(question) else 7
            if len(events)>limit:
                # Show early and late events and the strongest disputed issues.
                indexes={0,len(events)-1}
                scored=sorted(range(1,len(events)-1),key=lambda n:(-len(KEY.findall(events[n][3])),n))
                indexes.update(scored[:limit-2]);chosen=[events[n] for n in sorted(indexes)]
            for d,i,short,full in chosen[:limit]:
                lines.append('- **'+d.strftime('%d %B %Y')+':** '+format_piece(short,i))
        else:
            for i,_,p in rank(items,focus_q)[:5]:
                lines.append('- '+format_piece(p,i))
        state=next(((i,p) for i,_,p in reversed(items) if STATUS.search(p)),None)
        if state:
            lines.extend(['### Current position in the records','- '+format_piece(state[1],state[0],350)])
    elif not highlights:
        keywords=terms(focus_q)
        matched=[p for p in rank(items,focus_q) if keywords&terms(p[2])]
        lines.append('### Relevant facts')
        if matched:
            for i,_,p in matched[:5]:lines.append('- '+format_piece(p,i,380))
        else:
            lines.append('No retrieved sentence clearly answers that question. Try a more specific keyword or date.')
    lines.append('These points summarize only the retrieved documents; disputed statements are not court findings.')
    return '\n\n'.join(lines)
