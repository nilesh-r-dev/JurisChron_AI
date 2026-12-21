"""Member-only source-grounded responses and persisted, authenticated PDF downloads."""
import io
import json
import re
from xml.sax.saxutils import escape
from starlette.responses import Response

DIALOGUE_VERSION = 2
PUBLIC_LAW_ROUTING_VERSION = 1
SHARED_KNOWLEDGE_VERSION = 1
# JC_HYBRID_V1
LINK = '[Download case PDF](/api/member/reports/{id}/download)'
FIELDS = {
    'case number': r'case\s*(?:no\.?|number|id)\s*[:#]?\s*',
    'petitioner': r'petitioner\s*:\s*',
    'respondent': r'respondent\s*:\s*',
    'plaintiff': r'plaintiff\s*:\s*',
    'defendant': r'defendant\s*:\s*',
    'accused': r'accused\s*:\s*',
    'hearing date': r'(?:next\s+)?hearing\s+date\s*:\s*',
    'recorded date': r'(?<!hearing\s)\bdate\s*:\s*',
    'section reference': r'(?:legal\s+)?section(?:s)?\s*[:.]?\s*',
}
LABEL = re.compile(r'(?<!\w)(?:'+'|'.join('(?P<f'+str(i)+'>'+p+')' for i,p in enumerate(FIELDS.values()))+r')',re.I)
DATE = re.compile(r'\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}\s+[A-Za-z]+\s+\d{4}',re.I)
COURT = re.compile(r'^\s*(?:IN THE\s+)?(?:(?:HIGH|DISTRICT|SUPREME|SESSIONS|CIVIL|FAMILY|MAGISTRATE[\'’]?S?)\s+COURT)(?:[ \t]+OF [^\n]{1,90}?)?(?=[ \t]*(?:\n|$|Case\s*(?:No|Number|ID)\b))',re.I|re.M)
SUMMARY = re.compile(r'\b(?:summari[sz]e|summary|overview|case brief|what happen(?:ed|s)?|explain (?:this|the|my) (?:case|document|file)|what is (?:this|the) case about|explain (?:what|it|here)|(?:describe|explain) (?:the )?(?:events|background))\b|सारांश|थोडक्यात|समजावून|समझाइए|समझाओ|क्या हुआ',re.I)
FOLLOW = re.compile(r'^(?:why(?:\s+(?:is that|did that happen|was this))?|what(?:\s+(?:is this|does that mean|happened))?|tell me more(?: about (?:this|that|it))?|explain(?: more| this| that| it)?|more details|क्यों|कसे|का|काय|और बताओ|अधिक सांगा)[\s?!.,]*$',re.I)
PDF = re.compile(r'^(?:(?:please\s+)?(?:generate|create|make|export|download|prepare|save|give me|send me)\s+(?:(?:a|the|this|my)\s+)?(?:(?:case|document|summary)\s+)?(?:pdf(?:\s+(?:report|file))?|report\s+(?:as|in)\s+pdf)(?:\s+(?:of|for)\s+(?:this|the|my)\s+case)?(?:\s+please)?|(?:case\s+)?pdf(?:\s+report)?|(?:पीडीएफ|pdf)\s*(?:बनाओ|बनवा|तयार करा|द्या|बनाइए))[\s.!?]*$',re.I)

def plain(value):
    return re.sub(r'\s+',' ',str(value)).strip()

def md(value):
    # Uploaded text is evidence, not executable Markdown or an instruction.
    return re.sub(r'([\\`*_{}\[\]<>])',r'\\\1',plain(value))

def metadata(sources):
    facts=[]
    for s in sources:
        text=s['text']
        matches=list(LABEL.finditer(text))
        for index,m in enumerate(matches):
            name=list(FIELDS)[int(m.lastgroup[1:])]
            end=matches[index+1].start() if index+1<len(matches) else len(text)
            raw=text[m.end():end].split('\n',1)[0].strip(' :;,.')
            if name in ('hearing date','recorded date'):
                d=DATE.match(raw);raw=d.group() if d else ''
            elif name=='section reference':
                # Only retain explicit reference, not following narrative.
                d=re.match(r'[0-9]+[A-Za-z]?(?:\s*\([A-Za-z0-9]+\))?(?:\s+(?:IPC|BNS|CrPC|BNSS|CPC|of the Indian Penal Code))?\b',raw,re.I)
                raw=d.group() if d else ''
            if raw and len(raw)<=180:
                facts.append((name,raw,s['label']))
        for match in COURT.finditer(text):
            facts.append(('court',plain(match.group()),s['label']))
    return list(dict.fromkeys(facts))

def docket_only(sources,facts):
    if not facts or sum(len(s['text']) for s in sources)>1450:return False
    if len({f[0] for f in facts})<2:return False
    for s in sources:
        rest=COURT.sub('',s['text'])
        for name,value,label in facts:
            if label==s['label'] and name!='court':
                rest=re.sub(re.escape(value),'',rest,count=1,flags=re.I)
        rest=LABEL.sub('',rest)
        rest=re.sub(r'[^\w]+',' ',rest).strip()
        # Do not treat narrative, allegations or issue descriptions as a mere docket.
        if rest and not re.fullmatch(r'(?:case|record|details|information|court|document|no)(?:\s+(?:case|record|details|information|court|document|no))*',rest,re.I):
            return False
    return True

def summary(sources,facts=None,short=False):
    facts=metadata(sources) if facts is None else facts
    lines=['## Case in simple language']
    if short:
        lines.append('This uploaded record identifies a court case and lists its basic details. It is not a complete account of what happened.')
    elif facts:
        lines.append('Here are the details expressly recorded in the selected evidence. Different documents may give different versions.')
    else:
        lines.append('The selected documents contain the following recorded information. The extracts below are documentary evidence, not court findings.')
    display={'case number':'Case number','court':'Court','petitioner':'Petitioner','respondent':'Respondent','plaintiff':'Plaintiff','defendant':'Defendant','accused':'Accused (as labelled)','section reference':'Section referenced','recorded date':'Date recorded','hearing date':'Listed hearing date'}
    for key,val,ref in facts[:22]:
        lines.append('- **'+display[key]+':** '+md(val)+' ['+ref+']')
    if not short:
        lines.append('\n**Relevant recorded passages**')
        for s in sources[:5]:
            excerpt=plain(s['text'])
            if len(excerpt)>520:
                head=excerpt[:520]; boundary=max(head.rfind('. '),head.rfind('; '),head.rfind(' '))
                excerpt=head[:boundary if boundary>250 else 520]+'…'
            lines.append('- '+md(excerpt)+' ['+s['label']+']')
        lines.append('\nThis is a source overview, not a complete narrative or independent fact-check.')
    else:
        lines.append('\n**What is not explained:** This record does not give the factual background, evidence, reasons for filing, or a judgment. A listed hearing date is not proof that the hearing occurred.')
    return '\n\n'.join(lines)

def followup_query(question,turns):
    if not FOLLOW.fullmatch(question.strip()) or not turns:return question
    prior=next((t['question'] for t in reversed(turns) if not FOLLOW.fullmatch(t['question'].strip()) and not PDF.fullmatch(t['question'].strip())),None)
    return question+'\nPrevious question in this conversation: '+prior if prior else question

def validated(answer,sources):
    if not isinstance(answer,str):return None
    answer=re.sub(r'(?:\[\s*S\s*(\d+)\s*\]|【\s*S\s*(\d+)\s*】)',lambda m:'[S'+(m[1] or m[2])+']',answer,flags=re.I).strip()
    refs=set(re.findall(r'\[S\d+\]',answer))
    expected={'['+s['label']+']' for s in sources}
    if not refs or not refs<=expected or len(re.sub(r'\[S\d+\]','',answer).strip())<2 or '<think>' in answer.lower():return None
    return answer

# The selected case is context, not a command to replay its summary on every turn.
# Resolve action/clarification before retrieval. Use the model only when needed.
AMBIGUOUS = re.compile(r'^(?:what|huh|sorry|what do you mean|what is this|what does that mean|what is that|काय|क्या|मतलब)[\s?!.,]*$',re.I)
WHY = re.compile(r'^(?:why|why is that|why did that happen|why was this|क्यों|का)[\s?!.,]*$',re.I)
MORE = re.compile(r'^(?:tell me more(?: about (?:this|that|it))?|explain more|more details|अधिक सांगा|और बताओ)[\s?!.,]*$',re.I)
GREETING = re.compile(r'^(?:hi+|hey+|hello+|good morning|good evening|namaste|नमस्कार|नमस्ते|thanks|thank you|ok(?:ay|ey)?)[\s!.?]*$',re.I)
IDENTITY = re.compile(r'^(?:(?:please|ok(?:ay|ey)?)\s+)*(?:who are you|tell me about yourself|introduce yourself|what are you doing)[\s?.!]*$',re.I)
# Unambiguously independent topics. Other questions retain case context rather
# than silently treating a legal reference as unrelated general knowledge.
GENERAL = re.compile(r'\b(?:machine learning|artificial intelligence|deep learning|neural network|python programming|bread rise|photosynthesis|weather forecast|capital of|how (?:do|can) i (?:use|learn) ai|what is ai\b|what is pdf\b|general question|unrelated question)\b',re.I)
CASE_CUE = re.compile(r'\b(?:this case|the case|my case|this document|the document|selected record|uploaded|in this file|evidence|claimant|petitioner|respondent)\b',re.I)
FIELD_PATTERNS = {
    'case number':r'\bcase\s*(?:number|no\.?|id)\b',
    'petitioner':r'\bpetitioner\b',
    'respondent':r'\brespondent\b',
    'plaintiff':r'\bplaintiff\b',
    'defendant':r'\bdefendant\b',
    'accused':r'\baccused\b',
    'hearing date':r'\b(?:hearing|next\s+hearing|hearing\s+date|date\s+of\s+hearing)\b',
    'recorded date':r'\b(?:recorded date|document date|date of (?:the )?(?:record|document))\b',
    'section reference':r'\b(?:section|provision)\b',
    'court':r'\b(?:which court|court name|name of (?:the )?court|what court)\b',
}
FIELD_LABELS = {'case number':'Case number','court':'Court','petitioner':'Petitioner','respondent':'Respondent','plaintiff':'Plaintiff','defendant':'Defendant','accused':'Accused (as labelled)','section reference':'Section referenced','recorded date':'Date recorded','hearing date':'Recorded hearing date'}
FIELD_ASK = re.compile(r'\b(?:who|what|which|when|give|tell|show|name|list|identify)\b',re.I)
REASON = re.compile(r'\b(?:why|reason|how did|what happened|what happen|what occurred|allegations?|evidence|verdict|judgment|judgement|sentence|guilty|innocent|punishment|convict(?:ed|ion)?|acquit(?:ted|tal)?|outcome|result|decision)\b',re.I)
STALE_TERMS = {'the','this','that','what','which','when','where','does','were','was','are','did','who','why','how','can','could','would','please','tell','explain','case','document','file','record','about','from','here','there','give','answer','more','details','now','happen','happened','happens','whatsoever','what','question','amount','paid','date','payment','invoice','evidence','information','means','mean','have','has','been','make','help','understand'}

def report_text(sources):
    # Report body can be rebuilt from the immutable source snapshot attached
    # to the saved turn. The chat response need not contain the full report.
    facts=metadata(sources)
    return summary(sources,facts,docket_only(sources,facts)).replace(
        'This uploaded record identifies a court case and lists its basic details. It is not a complete account of what happened.',
        'These retrieved passages identify a court case and its basic details. They do not provide a complete account of what happened.').replace(
        'This record does not give the factual background','These retrieved passages do not give the factual background')

def fact_values(facts,key):
    return list(dict.fromkeys((v,r) for k,v,r in facts if k==key))

def direct_fields(question,facts):
    q=question.casefold()
    if SUMMARY.search(question) or REASON.search(question):return None
    requested=[k for k,p in FIELD_PATTERNS.items() if re.search(p,q,re.I)]
    if not requested or not (FIELD_ASK.search(q) or len(q.split())<=4):return None
    # Do not interpret a statutory section or equate its citation with a finding.
    if requested==['section reference'] and re.search(r'\b(?:mean(?:ing|s)?|explain|define|punishment|offen[cs]e|what is (?:ipc|bns|section))\b',q):
        references=fact_values(facts,'section reference')
        if references:
            return 'The document references '+', '.join(md(v)+' ['+r+']' for v,r in references)+'. It does not include the statutory wording or establish that an offence occurred. To interpret the law, check an authoritative legal source.'
        return None
    # For a date question, distinguish a listed date from proof that an event occurred.
    if 'hearing date' in requested and re.search(r'\b(?:occur|take place|actually|held|happened|attend)\b',q):return None
    lines=[]
    for key in requested:
        vals=fact_values(facts,key)
        if not vals:continue
        distinct={v.casefold() for v,_ in vals}
        if len(distinct)>1:
            lines.append('**'+FIELD_LABELS[key]+':** The records differ: '+'; '.join(md(v)+' ['+r+']' for v,r in vals)+'.')
        else:
            v=vals[0][0];refs=' '.join('['+r+']' for _,r in vals)
            lines.append('**'+FIELD_LABELS[key]+':** '+md(v)+' '+refs+'.')
        if key=='hearing date':
            lines.append('This is the listed date, not confirmation that a hearing took place.')
    # Answer only the fields actually retrieved. No fabricated missing facts.
    if not lines:return None
    for key in requested:
        if not fact_values(facts,key):lines.append('The selected passages do not state the '+key+'.')
    return '\n\n'.join(lines)

def docket_overview(facts):
    # A short docket has no narrative: explain what it does establish.
    lines=['The uploaded document is a basic court-case record, not a description of the incident.']
    for key in ('case number','petitioner','respondent','plaintiff','defendant','accused','section reference','recorded date','hearing date','court'):
        vals=fact_values(facts,key)
        if vals:lines.append('**'+FIELD_LABELS[key]+':** '+'; '.join(md(v)+' ['+r+']' for v,r in vals)+'.')
    return '\n'.join([lines[0],'','']+['- '+v for v in lines[1:]]+['','It does not explain what happened, why the case was filed, what evidence exists, or what the court decided. Upload the complaint, order or judgment to know more.'])

def docket_events(facts):
    def cited(key):
        return '; '.join(md(v)+' ['+r+']' for v,r in fact_values(facts,key))
    number=cited('case number')
    parties=[]
    for key in ('petitioner','respondent','plaintiff','defendant','accused'):
        value=cited(key)
        if value:parties.append(FIELD_LABELS[key]+': '+value)
    first='The document identifies '+('case '+number if number else 'a court case')+'.'
    if parties:first+=' '+ '; '.join(parties)+'.'
    section=cited('section reference')
    if section:first+=' It references Section '+section+'.'
    return first+'\n\nIt does not describe the actual incident, allegations, evidence or judgment. I cannot determine what happened from this record alone. Please upload the complaint or court order.'

def fallback_excerpt(question,sources):
    # Use distinctive terms to choose only a relevant passage, never every chunk.
    words={x.casefold() for x in re.findall(r'[\w-]{3,}',question) if x.casefold() not in STALE_TERMS}
    ids={x.casefold() for x in re.findall(r'\b[A-Za-z]{2,}[-/]\d+[A-Za-z0-9/-]*\b',question)}
    ranked=[]
    for s in sources:
        for chunk in re.split(r'(?<=\.)\s+|\n{2,}',s['text']):
            candidate=plain(chunk)
            if not candidate:continue
            low=candidate.casefold()
            tokens=set(re.findall(r'[\w-]{3,}',low))
            score=len(words&tokens)+3*sum(i in low for i in ids)
            if score and (not ids or any(i in low for i in ids)):
                ranked.append((score,candidate,s['label']))
    if not ranked:return None
    _,value,label=max(ranked,key=lambda x:x[0])
    if len(value)>420:
        # Do not cut away the reference that makes this passage relevant.
        pos=next((value.casefold().find(i) for i in ids if i in value.casefold()),0)
        start=max(0,pos-100)
        value=('…' if start else '')+value[start:start+420]+('…' if start+420<len(value) else '')
    return 'The relevant record states: “'+md(value)+'” ['+label+']. I cannot confirm anything beyond that passage.'

def short_fallback(question,facts,short,sources,turns):
    if short:
        if WHY.fullmatch(question.strip()) or re.search(r'\b(?:why|reason)\b',question,re.I):
            return 'The uploaded record does not explain why the case was filed. It only lists basic case details. The complaint or order is needed for the reason.',sources
        if SUMMARY.search(question):
            if re.search(r'\bwhat happen(?:ed|s)?\b',question,re.I):return docket_events(facts),sources
            return docket_overview(facts),sources
        if MORE.fullmatch(question.strip()):
            return 'There is no additional factual background in the uploaded record. I can explain a specific recorded field, such as the parties, section reference or hearing date. Which would you like?',sources
        return 'The uploaded record does not contain enough information to answer that question directly. It gives only case identification, dates and listed references. Please share the relevant complaint, order or judgment.',sources
    if SUMMARY.search(question):
        if turns and any(t.get('status')=='retrieved' and SUMMARY.search(t['question']) for t in turns[-4:]):
            return 'The available passages have already been summarized. I cannot establish a more detailed narrative from them right now. Ask about a particular event or record, or upload a more complete document.',sources
        return summary(sources,facts,False),sources
    if WHY.fullmatch(question.strip()) or MORE.fullmatch(question.strip()):
        return 'I cannot establish the additional explanation from the retrieved passages. Which specific fact, event or source should I examine?',[]
    excerpt=fallback_excerpt(question,sources)
    if excerpt:return excerpt,sources
    return 'I could not find a passage that directly answers that question. Please identify the event, record number or document you want me to examine.',[]

async def generate_turn(space,session_id,question):
    from backend.app.services import member_workspace as m
    history=space.detail(session_id);turns=history['turns'];seq=turns[-1]['seq'] if turns else 0
    if seq>=200:m.problem('Start a new conversation.',409)
    case_id=history['session']['case_id']
    q=question.strip()
    def save(answer,status='ok',sources=None):
        return space.add_turn(session_id,seq,question,answer,status,sources or [])
    report=bool(PDF.fullmatch(q))
    last=turns[-1] if turns else None
    # Statutes are public reference data, never private owner evidence.
    from backend.app.services import public_law, shared_knowledge as shared, hybrid_answer as hybrid
    import asyncio
    if not report:
        if q.lower().startswith('knowledge:'):
            prompt=q.split(':',1)[1].strip()
            if not prompt:return save('Enter a question after knowledge:.','clarification_required')
            found=await hybrid.learned(prompt,True)
            return save(found['answer'],found['status'],found['sources'])
        # Exact statute lookups work in any chat. Generic legal research must
        # not override selected-case evidence or an explicit document request.
        legal=await hybrid.legal(q,turns,not case_id,False,not case_id and not CASE_CUE.search(q))
        if legal:
            return save(legal['answer'],legal['status'],legal['sources'])
        if last and any(s.get('source_kind')=='public_statute' for s in last.get('sources',[])):
            if AMBIGUOUS.fullmatch(q) or WHY.fullmatch(q) or MORE.fullmatch(q):
                return save('Would you like the meaning, punishment, or the corresponding IPC/BNS provision? Tell me which part you want explained.')
    if not case_id and not report and (CASE_CUE.search(q) or re.search(r'\b(?:my|uploaded|selected)\s+(?:pdf|documents?|files?|cases?)\b',q,re.I)):
        return save('No case is selected in this conversation. Select your case using Case context (start a new chat if necessary). I can then retrieve its uploaded documents. Other users’ records are never searched.')
    if report and not case_id:
        return save('Select a case with uploaded documents, then ask me to generate its PDF report.')
    if GREETING.fullmatch(q):
        if re.match(r'(?i)^(?:thanks|thank you|ok)',q):return save('You’re welcome. What would you like to ask next?')
        return save('Hello! How can I help you today?')
    if IDENTITY.fullmatch(q):
        return save('I am JurisChron AI, your local research assistant. I can explain uploaded records, help with general questions and create source-based case reports.')
    if not report and last and last.get('status')=='report_ready':
        if AMBIGUOUS.fullmatch(q) or WHY.fullmatch(q):
            return save('Do you mean what the PDF contains, or what happened in the case? Your PDF is ready; use the download link in my previous message.')
        if MORE.fullmatch(q):
            return save('The PDF contains the case details and the retrieved source passages. It does not add unsupported findings. Use the download link above to read it.')
        if re.search(r'\b(?:how (?:do|can) i download|where (?:is|can i find) (?:the |my )?pdf|download link)\b',q,re.I):
            return save('Use the report download link in my previous message.')
    if AMBIGUOUS.fullmatch(q):
        if not case_id:return save('Which topic would you like me to explain?')
        if last:return save('Which part would you like me to explain: what happened, the parties, the hearing date, or the section referenced?')
        return save('Would you like a summary of this case or an explanation of a specific part of the document?')
    explicit_general=bool(GENERAL.search(q) and not CASE_CUE.search(q))
    if not case_id or explicit_general:
        if not case_id:
            learned=await hybrid.learned(q)
            if learned:return save(learned['answer'],learned['status'],learned['sources'])
        # Do not send case evidence or old report contents with unrelated questions.
        general_turns=[t for t in turns if not t.get('sources') and t.get('status') not in ('report_ready','unavailable','not_found','clarification_required')][-6:]
        try:
            answer=await m.ollama_answer(q,general_turns,[],None)
            if not isinstance(answer,str) or not answer.strip():raise ValueError('empty answer')
            return save(answer)
        except Exception as exc:
            m.LOG.warning('Member general generation failed: %s',type(exc).__name__)
            import httpx
            if isinstance(exc,httpx.TimeoutException):detail='Ollama did not finish in time. The model may be loading or busy.'
            elif isinstance(exc,httpx.ConnectError):detail='Cannot connect to the local Ollama service at port 11434.'
            elif isinstance(exc,httpx.HTTPStatusError) and exc.response.status_code==404:detail='Ollama did not find the configured model or chat endpoint. Check ollama list for '+m.MODEL+'.'
            elif isinstance(exc,ValueError):detail='Ollama returned no usable final answer.'
            else:detail='The local model request failed. Check the Ollama service and backend terminal.'
            return save(detail+' Your question is saved; please try again.','unavailable')
    with space.connect() as c:
        case_title=space.find_case(c,case_id)['title']
        chunk_count=c.execute('SELECT COUNT(*) FROM chunks ch JOIN documents d ON d.id=ch.document_id WHERE d.case_id=?',(case_id,)).fetchone()[0]
    # Strip report and purely clarifying turns from topical retrieval context.
    substantive=[t for t in turns if t.get('sources') and t.get('status')!='report_ready' and not any(s.get('source_kind') in ('public_statute','public_judgment','published_learning') for s in t['sources'])]
    query='case overview summary' if report else followup_query(q,substantive)
    sources=space.context(case_id,query)
    if not sources:return save('This case has no readable uploaded documents yet. Add evidence in Case Library, then ask again.','no_sources')
    facts=metadata(sources);short=chunk_count==len(sources) and docket_only(sources,facts)
    if report:
        try:render_report(case_title,report_text(sources),sources)
        except Exception as exc:
            m.LOG.warning('Member report creation failed: %s',type(exc).__name__)
            return save('The case report could not be rendered. Your evidence and chat are preserved. Please check the PDF report service.','retrieved',sources)
        # Persist only a short acknowledgement + authenticated download link.
        # The full report is rebuilt from this turn's saved source snapshot.
        return save('Your case PDF is ready. It includes the recorded case details and source references.','report_ready',sources)
    if short:
        direct=direct_fields(q,facts)
        if direct:return save(direct,'retrieved',sources)
        # A complete docket-only record cannot answer factual narrative questions.
        # Do not ask the model to invent one.
        answer,refs=short_fallback(q,facts,True,sources,substantive)
        return save(answer,'retrieved',refs)
    try:
        answer=await m.ollama_answer(query,substantive[-6:],sources,case_title)
    except Exception as exc:
        m.LOG.warning('Member model generation failed: %s',type(exc).__name__)
        answer=None
    answer=validated(answer,sources)
    if answer:
        previous=substantive[-1] if substantive else None
        if previous and plain(answer)==plain(previous['answer']) and not SUMMARY.search(q):
            answer=None
    if answer:return save(answer,'draft',sources)
    m.LOG.info('Member response lacks usable source citations; using a targeted fallback.')
    direct=direct_fields(q,facts)
    if direct:return save(direct,'retrieved',sources)
    answer,refs=short_fallback(q,facts,False,sources,substantive)
    return save(answer,'retrieved',refs)

def render_report(title,answer,sources):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from pathlib import Path
    import os
    regular='Helvetica';bold='Helvetica-Bold'
    # Use a Unicode font when available. Complex-script shaping can still be limited.
    for reg,bd in [(Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts/arial.ttf',Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts/arialbd.ttf'),(Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'),Path('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'))]:
        if reg.is_file() and bd.is_file():
            try:
                pdfmetrics.registerFont(TTFont('JCReportRegular',str(reg)))
                pdfmetrics.registerFont(TTFont('JCReportBold',str(bd)))
                regular='JCReportRegular';bold='JCReportBold';break
            except Exception:pass
    styles=getSampleStyleSheet()
    styles.add(ParagraphStyle(name='JCHeadline',fontName=bold,fontSize=23,leading=28,textColor=colors.HexColor('#142e42'),spaceAfter=14))
    styles.add(ParagraphStyle(name='JCSection',fontName=bold,fontSize=12,leading=16,textColor=colors.HexColor('#146b70'),spaceBefore=12,spaceAfter=6))
    styles.add(ParagraphStyle(name='JCBody',fontName=regular,fontSize=10,leading=15,spaceAfter=7,splitLongWords=True))
    def p(t,style='JCBody'):
        t=re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]',' ',str(t))
        return Paragraph(escape(t),styles[style])
    story=[p('JurisChron AI | Case report','JCHeadline'),p(title,'JCSection'),p('Source-based report from the selected private case. Not an independent court finding or legal opinion.')]
    for line in answer.splitlines():
        if not line.strip() or line.startswith('Your source-based case PDF is ready') or line.startswith('[Download case PDF]'):continue
        heading=line.startswith('#') or (line.startswith('**') and line.endswith('**'))
        line=re.sub(r'^#+\s*','',line).replace('**','')
        line=re.sub(r'\\([\\`*_{}\[\]<>])',r'\1',line)
        story.append(p(line,'JCSection' if heading else 'JCBody'))
    story.append(p('Source references','JCSection'))
    for s in sources:
        story.append(p('['+s['label']+'] '+s['filename']+(' | PDF page '+str(s['page']) if s['page'] else ' | Document text'),'JCSection'))
        story.append(p(s['text']))
    story.append(p('Scope: this report covers retrieved passages, not every page of the case. See the original documents for exact text, including any non-Latin-script text that renders imperfectly.'))
    stream=io.BytesIO()
    def footer(c,d):
        c.setFont(regular,9);c.setFillColor(colors.HexColor('#526477'));c.drawString(42,27,'JurisChron AI • Private case report');c.drawRightString(A4[0]-42,27,'Page '+str(d.page))
    SimpleDocTemplate(stream,pagesize=A4,rightMargin=42,leftMargin=42,topMargin=42,bottomMargin=45,title='JurisChron case report',author='JurisChron AI').build(story,onFirstPage=footer,onLaterPages=footer)
    return stream.getvalue()

def report_response(space,turn_id):
    from backend.app.services import member_workspace as m
    with space.connect() as c:
        r=c.execute("""SELECT t.answer,t.sources,ca.title FROM turns t JOIN sessions s ON s.id=t.session_id JOIN cases ca ON ca.id=s.case_id WHERE t.id=? AND t.status='report_ready'""",(turn_id,)).fetchone()
    if not r:m.problem('Report not found.',404)
    sources=json.loads(r['sources'])
    body=r['answer'] if '## Case in simple language' in r['answer'] else report_text(sources)
    raw=render_report(r['title'],body,sources)
    return Response(raw,media_type='application/pdf',headers={'Content-Disposition':'attachment; filename="JurisChron_case_report.pdf"','Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})
