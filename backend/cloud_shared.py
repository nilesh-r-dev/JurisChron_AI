"""Shared retrieval: only owner-approved public library sources, never private cases.
The existing verified-session transaction is supplied by callers. No new grants.
"""
import re
from urllib.parse import urlsplit
from backend.cloud_case_summary import is_followup, safe_md, trim, sentences, complete_text

STOP=set('a an the it its i me my about what which why how when where who tell give explain simple language please is are was were be been being of in on by to from for with that this these those and or can could would should do does did find search law legal judgment judgments case cases statute statutory section article above previous again more'.split())
ACTS={
 'Constitution':r'constitution(?: of india)?|indian constitution',
 'IPC':r'ipc|indian penal code',
 'BNS':r'bns|bharatiya nyaya sanhita',
 'CrPC':r'crpc|code of criminal procedure',
 'BNSS':r'bnss|bharatiya nagarik(?:a)? suraksha sanhita',
 'CPC':r'cpc|code of civil procedure',
 'IEA':r'iea|indian evidence act|evidence act',
 'BSA':r'bsa|bharatiya sakshya adhiniyam',
 'ContractAct':r'indian contract act|contract act|ica',
 'TransferOfPropertyAct':r'transfer of property act|tpa',
 'NegotiableInstrumentsAct':r'negotiable instruments act|ni act',
 'LimitationAct':r'limitation act',
 'SpecificReliefAct':r'specific relief act',
 'ArbitrationAct':r'arbitration and conciliation act|arbitration act',
 'ITAct':r'information technology act|it act',
 'ConsumerProtectionAct':r'consumer protection act',
 'HinduMarriageAct':r'hindu marriage act|hma',
 'HinduSuccessionAct':r'hindu succession act',
 'POCSOAct':r'pocso(?: act)?',
 'NDPSAct':r'ndps(?: act)?',
 'CompaniesAct':r'companies act',
 'IBC':r'ibc|insolvency and bankruptcy code',
 'RTIAct':r'right to information act|rti act',
 'MotorVehiclesAct':r'motor vehicles? act|mva',
 'CommercialCourtsAct':r'commercial courts? act',
 'FamilyCourtsAct':r'family courts? act',
 'IndianSuccessionAct':r'indian succession act',
 'DomesticViolenceAct':r'protection of women from domestic violence act|domestic violence act',
 'MaharashtraRentControlAct':r'maharashtra rent control act',
 'MediationAct':r'mediation act',
 'RegistrationAct':r'registration act',
 'SaleOfGoodsAct':r'sale of goods act',
 'SpecialMarriageAct':r'special marriage act',
 'RERA':r'real estate (?:regulation and development )?act|rera',
 'LegalServicesAct':r'legal services authorities act',
 'SCSTAct':r'(?:sc[/ &]+st|scheduled castes and scheduled tribes)(?: prevention of atrocities)? act',
}
LEGAL=re.compile(r'\b(?:law|legal|statute|act|section|article|judgments?|precedents?|ipc|bns|bnss|crpc|cpc|bsa|constitution|court|contract|property dispute|bail|fundamental rights|penalty|punishment|cheque (?:dishonou?r|bounce)|traffic rules?|driving rules?|road traffic|motor vehicles?|fundamental duties|constitutional rights)\b|कायदा|कलम|धारा|न्यायालय',re.I)
FOLLOW=re.compile(r'\b(?:above|previous|again|simpler|simple way|that|this|why|explain more|tell more)\b',re.I)
NUMBER=r'([1-9][0-9]{0,2}[a-z]{0,3})(?![a-z0-9])'
MARK=r'(?:sections?|sec\.?|articles?|art\.?)'
PUBLIC_WHERE="""s.status='published' AND s.published_at IS NOT NULL
 AND s.studio_metadata->>'kind'='public_index' AND s.source_type IN ('law','judgment')
 AND EXISTS(SELECT 1 FROM jc_cloud.workspace_admins a WHERE a.user_id=s.created_by)"""
SELECT="""SELECT s.id::text AS source_id,s.title AS filename,s.source_url,s.source_type,
 k.chunk_no,k.locator AS source_reference,k.content
 FROM jc_cloud.knowledge_chunks k JOIN jc_cloud.knowledge_sources s ON s.id=k.source_id WHERE """

def official(url):
    try:
        u=urlsplit(url);h=u.hostname or ''
        return (u.scheme=='https' and not u.username and not u.password and u.port in (None,443)
                and (h.endswith('.gov.in') or h.endswith('.nic.in') or h in ('gov.in','nic.in')))
    except (ValueError,TypeError,AttributeError):return False

def act_names(q):
    return [a for a,p in ACTS.items() if re.search(r'(?<!\w)(?:'+p+r')(?!\w)',q,re.I)]

def exact_ref(q):
    """One unambiguous Indian Act/article. Never turn a bare Section into a guess."""
    acts=act_names(q)
    refs=[]
    for a in acts:
        p=r'(?<!\w)(?:'+ACTS[a]+r')(?!\w)'
        for pat in (p+r'[ ,]*(?:(?:18|19|20)\d{2}\b[ ,]*)?(?:'+MARK+r'\s*)?'+NUMBER,
                    MARK+r'\s*'+NUMBER+r'\s*(?:of\s+(?:the\s+)?)?'+p):
            refs.extend((a,m.group(1).upper()) for m in re.finditer(pat,q,re.I))
    explicit=[m.group(1).upper() for m in re.finditer(MARK+r'\s*'+NUMBER,q,re.I)]
    if len(acts)==1:refs.extend((acts[0],n) for n in explicit)
    elif not acts and re.search(r'\barticles?\s*'+NUMBER,q,re.I):
        refs.extend(('Constitution',n) for n in explicit)
    refs=list(dict.fromkeys(refs))
    if len(refs)==1 and len(acts)<=1:return refs[0]
    if refs or explicit:return False
    return None

def words(q):
    for a in act_names(q):q=re.sub(r'(?<!\w)(?:'+ACTS[a]+r')(?!\w)',' ',q,flags=re.I)
    return list(dict.fromkeys(w.casefold() for w in re.findall(r'[^\W_]+',q,re.UNICODE)
                              if 2<=len(w)<=60 and w.casefold() not in STOP and w.casefold() not in QUERY_FILLER))[:12]

# Retrieval should match the subject, not instructions about answer length.
QUERY_FILLER=set("detail details detailed exactly exact elaborate describe definition define meaning means example examples briefly brief summary summarize summarise full form simple words language easy understand follow followup up information discuss explain list provide write answer clarify question".split())
TOPIC_TRAFFIC=re.compile(r'\b(?:traffic rules?|driving rules?|road traffic rules?)\b',re.I)

def topic(question):
    # A broad natural-language overview maps to existing official provisions;
    # a specific request never silently changes its Act or section.
    if exact_ref(question) is not None:
        return None
    cleaned=re.sub(TOPIC_TRAFFIC,' ',question)
    if TOPIC_TRAFFIC.search(question) and not (set(words(cleaned))-{'india','indian','basic','important','common','general','main','road','safety'}):
        return ('MotorVehiclesAct',('112','119','129','185','194B'))
    if re.search(r'\bbreach of contract\b',question,re.I) and re.search(r'\b(?:damages|remed(?:y|ies)|compensation)\b',question,re.I) and not act_names(question):
        return ('ContractAct',('73','74','75'))
    if re.search(r'\bcheque (?:bounce|bouncing|dishonou?r)\b',question,re.I):
        rest=re.sub(r'\bcheque (?:bounce|bouncing|dishonou?r)\b',' ',question,flags=re.I)
        if not (set(words(rest))-{'india','indian','punishment','penalty','offence','offense','legal','consequences'}):
            return ('NegotiableInstrumentsAct',('138',))
    return None

def is_legal(question):
    return bool(LEGAL.search(question) or act_names(question) or exact_ref(question) or topic(question))

OVERVIEW_TERMS=set("define definition meaning means full form stands stand introduction introduce overview brief briefly basics basic summary summarize summarise detail details explain describe".split())

def overview_act(question):
    acts=act_names(question)
    if len(acts)==1 and exact_ref(question) is None and set(words(question))<=OVERVIEW_TERMS:
        return acts[0]
    return None

def question_context(question,history):
    if history and is_followup(question) and not LEGAL.search(question):
        # Resolve only a true follow-up, not a new topic beginning with "why".
        for old in reversed(history):
            prior=old.get('question','')
            if is_followup(prior):continue
            if LEGAL.search(prior) or act_names(prior):
                return prior[:500]
            break
    return question

def clip(body,terms,exact=False):
    if len(body)<=1800:return body
    if exact:return body[:1800]+'…'
    hits=[m.start() for w in terms for m in [re.search(r'(?<!\w)'+re.escape(w)+r'(?!\w)',body,re.I)] if m]
    at=max(0,min(hits)-250) if hits else 0
    return ('…' if at else '')+body[at:at+1800]+('…' if at+1800<len(body) else '')

def unlabelled_provision(c,act,number):
    """Recover a missing locator only from the same approved statute's page text.

    PDF extractors sometimes prefix a provision with footnote markers. Match
    an actual line-start heading, not a mention elsewhere, and reject contents
    pages and appendices. No public/private scope or stored data changes.
    """
    prefix=r'^[ \t]*(?:[*†‡§\uf000-\uf8ff]+[ \t]*)?(?:[0-9]{1,2}\[[ \t]*)?'
    heading=re.compile(prefix+re.escape(number)+r'\.[ \t]+',re.I|re.M)
    sql_pattern=r'(?n)^[[:blank:]]*[[:punct:]†‡]*(?:[0-9]{1,2}\[)?[[:blank:]]*'+re.escape(number)+r'\.[[:blank:]]+'
    c.execute(SELECT+PUBLIC_WHERE+""" AND s.source_type='law'
        AND lower(s.studio_metadata->>'legacy_id')=lower(%s)
        AND k.locator LIKE 'PDF page %%' AND k.content ~* %s
        ORDER BY k.chunk_no LIMIT 16""",(act+'.pdf',sql_pattern))
    result=[]
    for row in c.fetchall():
        text=row['content']
        if re.search(r'^\s*(?:ARTICLES\s+)?CONTENTS\b|^\s*[A-Z ]*APPENDIX\s+[IVX]+\b',text[:480],re.I|re.M):
            continue
        m=heading.search(text)
        if not m:continue
        body=number+'. '+text[m.end():]
        # End at the next independently numbered provision, not a paragraph
        # or short footnote numbered 1, 2, etc.
        base=re.match(r'(\d+)',number)
        if base:
            n=int(base.group(1))
            next_heading=re.search(prefix+r'(?:'+str(n)+r'[A-Z]{1,3}|'+str(n+1)+r'[A-Z]{0,3})\.[ \t]+',body[1:],re.I|re.M)
            if next_heading:
                # Do not mistake an alphanumeric child of the requested
                # number for the requested article (e.g. 21A vs 21).
                body=body[:next_heading.start()+1]
        if len(body)<105 or not re.search(r'\b(?:shall|may|means|must|entitled|notwithstanding|where|whoever|every|provided|no person|is hereby)\b',body,re.I):
            continue
        page=re.fullmatch(r'PDF page (\d+)',row['source_reference'] or '')
        if not page:continue
        result.append(dict(row,content=body,source_reference=('Article ' if act=='Constitution' else 'Section ')+number+' · PDF page '+page.group(1)))
        if len(result)>=3:break
    return result

def article_370_declaration(c):
    """Bring the 2019 operative declaration alongside the original provision."""
    c.execute(SELECT+PUBLIC_WHERE+""" AND s.source_type='law'
        AND lower(s.studio_metadata->>'legacy_id')='constitution.pdf'
        AND k.locator LIKE 'PDF page %%'
        AND k.content ~* %s AND k.content ~* %s
        ORDER BY k.chunk_no LIMIT 2""",
        (r'DECLARATION[[:space:]]+UNDER[[:space:]]+ARTICLE[[:space:]]+370',
         r'C[.]O[.][[:space:]]*273'))
    result=[]
    for row in c.fetchall():
        text=row['content']
        start=re.search(r'In exercise of the powers conferred by clause\s*\(3\)\s*of article 370',text,re.I)
        page=re.fullmatch(r'PDF page (\d+)',row['source_reference'] or '')
        if not start or not page:continue
        body=text[start.start():]
        if not re.search(r'all clauses of the said article 370 shall cease to be operative',re.sub(r'\s+',' ',body),re.I):continue
        result.append(dict(row,content=body,source_reference='Article 370 — Declaration C.O. 273 · PDF page '+page.group(1)))
    return result[:1]

def search(c,question,mode='all'):
    """Return source dictionaries with public source identity, not document IDs."""
    ref=exact_ref(question) if mode!='judgment' else None
    if ref is False:return []
    terms=words(question)
    overview=overview_act(question) if mode!='judgment' and ref is None else None
    mapped=topic(question) if mode!='judgment' and ref is None else None
    params=[]
    sql=SELECT+PUBLIC_WHERE
    if ref:
        act,number=ref
        label='Article' if act=='Constitution' else 'Section'
        sql+=" AND s.source_type='law' AND lower(s.studio_metadata->>'legacy_id')=lower(%s) AND k.locator LIKE %s ORDER BY k.chunk_no LIMIT 5"
        params=[act+'.pdf',label+' '+number+' · PDF page %']
    elif mapped:
        act,numbers=mapped
        sql+=" AND s.source_type='law' AND lower(s.studio_metadata->>'legacy_id')=lower(%s) AND k.locator LIKE ANY(%s) ORDER BY k.chunk_no LIMIT 8"
        params=[act+'.pdf',['Section '+n+' · PDF page %' for n in numbers]]
    elif overview:
        # Statute-name-only questions retrieve a verified introductory page.
        # IPC overview also retrieves BNS repeal/savings, rather than presenting IPC as universally current law.
        sql+=" AND s.source_type='law' AND ((lower(s.studio_metadata->>'legacy_id')=lower(%s) AND k.locator='PDF page 1')"
        params=[overview+'.pdf']
        if overview=='IPC':
            sql+=" OR (lower(s.studio_metadata->>'legacy_id')='bns.pdf' AND k.locator LIKE 'Section 358 · PDF page %%')"
        sql+=") ORDER BY CASE WHEN lower(s.studio_metadata->>'legacy_id')=lower(%s) THEN 0 ELSE 1 END,k.chunk_no LIMIT 4"
        params.append(overview+'.pdf')
    else:
        if not terms:return []
        # AND first: no arbitrary single-word matches to a multi-word question.
        # Search page text and named judgments (titles can be absent from later pages).
        sql+=" AND k.locator LIKE 'PDF page %%' AND (k.search_vector @@ plainto_tsquery('simple',%s) OR (s.source_type='judgment' AND to_tsvector('simple',s.title) @@ plainto_tsquery('simple',%s)))"
        params=[' '.join(terms),' '.join(terms)]
        if mode in ('law','judgment'):sql+=' AND s.source_type=%s';params.append(mode)
        elif re.search(r'\b(judgments?|precedents?|case law)\b',question,re.I):sql+=" AND s.source_type='judgment'"
        acts=act_names(question)
        if acts and mode!='judgment':
            sql+=" AND (s.source_type='judgment' OR lower(s.studio_metadata->>'legacy_id')=ANY(%s))"
            params.append([a.lower()+'.pdf' for a in acts])
        sql+=" ORDER BY ts_rank_cd(k.search_vector,plainto_tsquery('simple',%s),32) DESC,s.id,k.chunk_no LIMIT 24"
        params.append(' '.join(terms))
    c.execute(sql,tuple(params))
    rows=c.fetchall()
    ni138=(ref==('NegotiableInstrumentsAct','138') or mapped==('NegotiableInstrumentsAct',('138',)))
    if not rows and ni138:
        c.execute(SELECT+PUBLIC_WHERE+""" AND s.source_type='law'
            AND lower(s.studio_metadata->>'legacy_id')='negotiableinstrumentsact.pdf'
            AND k.locator='PDF page 28' AND k.content ~ %s ORDER BY k.chunk_no LIMIT 1""",
            (r'(?in)^[[:space:]]*138[.][[:space:]]+Dishonour of cheque',))
        rows=c.fetchall()
    if not rows and ref and not ni138:
        rows=unlabelled_provision(c,*ref)
    # The original text alone is misleading for Article 370. Include the
    # operative declaration from this same approved official source.
    if ref==('Constitution','370'):
        rows=list(rows)+article_370_declaration(c)
    # Match inflections and alternative phrasings only if the exact query found
    # nothing. Require at least two terms and a majority of meaningful terms;
    # never invent a match to a missing exact Act/section.
    if not rows and not ref and not mapped and not overview and len(terms)>=2:
        # The indexed OR prefilter limits work; the per-term count prevents
        # generic one-word matches. English stemming is restricted to these
        # already-matching candidates.
        joined=' OR '.join(terms)
        threshold=max(2,(len(terms)*2+2)//3)
        sql=SELECT+PUBLIC_WHERE+""" AND k.locator LIKE 'PDF page %%'
          AND k.search_vector @@ websearch_to_tsquery('simple',%s)
          AND (SELECT count(*) FROM unnest(%s::text[]) AS q(term)
               WHERE to_tsvector('english',k.content || ' ' || s.title) @@ plainto_tsquery('english',q.term)
                 AND numnode(plainto_tsquery('english',q.term))>0) >= %s"""
        params=[joined,terms,threshold]
        if mode in ('law','judgment'):sql+=' AND s.source_type=%s';params.append(mode)
        elif re.search(r'\b(judgments?|precedents?|case law)\b',question,re.I):sql+=" AND s.source_type='judgment'"
        acts=act_names(question)
        if acts and mode!='judgment':
            sql+=" AND (s.source_type='judgment' OR lower(s.studio_metadata->>'legacy_id')=ANY(%s))"
            params.append([a.lower()+'.pdf' for a in acts])
        sql+=" ORDER BY (SELECT count(*) FROM unnest(%s::text[]) q(term) WHERE to_tsvector('english',k.content || ' ' || s.title) @@ plainto_tsquery('english',q.term) AND numnode(plainto_tsquery('english',q.term))>0) DESC,ts_rank_cd(k.search_vector,websearch_to_tsquery('simple',%s),32) DESC,s.id,k.chunk_no LIMIT 24"
        params.extend([terms,joined])
        c.execute(sql,tuple(params))
        rows=c.fetchall()
    # Re-rank the broad lexical candidate set using proximity/coverage,
    # then diversify documents. Exact statutory identities keep their order.
    if not ref and not mapped and not overview and terms:
        q=set(terms)
        def relevance(r):
            content=r['content']
            # words() intentionally caps query terms at 12; use unbounded
            # tokenization for passage scoring, not its query parser.
            tok=set(re.findall(r'[^\W_]+',content.casefold()))
            title=set(re.findall(r'[^\W_]+',r['filename'].casefold()))
            local=max((len(q & set(re.findall(r'[^\W_]+',p.casefold()))) for p in sentences(content)),default=0)
            return 3*len(q & tok)+2*local+2*len(q & title)
        remaining=[(i,r,relevance(r)) for i,r in enumerate(rows) if official(r['source_url'])]
        counts={};ranked=[]
        while remaining and len(ranked)<8:
            best=max(remaining,key=lambda x:(x[2]-1.5*counts.get(x[1]['source_id'],0),-x[0]))
            remaining.remove(best);r=best[1];ranked.append(r)
            counts[r['source_id']]=counts.get(r['source_id'],0)+1
        rows=ranked
    out=[]
    for row in rows:
        r=dict(row)
        if not official(r['source_url']):continue
        if r['source_type'] not in ('law','judgment'):continue
        r['source_kind']='public_'+r.pop('source_type')
        if ni138 and r['source_reference']=='PDF page 28':
            start=re.search(r'^\s*138[.]\s+Dishonour of cheque',r['content'],re.I|re.M)
            if not start:continue
            body=r['content'][start.start():]
            end=re.search(r'^\s*139[.]\s+',body,re.M)
            r['content']=body[:end.start()] if end else body
        r['content']=clip(r['content'],terms,bool(ref or mapped))
        match=re.search(r'PDF page (\d+)',r['source_reference'] or '')
        r['page_no']=int(match.group(1)) if match else None
        out.append(r)
    # When explaining a specific IPC provision, also retrieve the approved
    # repeal/savings provision if present. Never replace an absent IPC section
    # with an unrelated source or infer current applicability.
    if ref and ref[0]=='IPC' and out:
        out.extend(search(c,'BNS Section 358','law')[:max(0,8-len(out))])
    return out

def public_locator(reference):
    """Short public citation label; never modify stored retrieval metadata."""
    return re.sub(r'(?:\s*[·—–,:-]\s*)?\bPDF\s+page\s+\d+\s*$', '', str(reference or ''), flags=re.I).strip()

def answer(question,sources):
    if not sources:
        if exact_ref(question) is False:return 'Specify the Act and section, or ask about one provision at a time.'
        return 'No reliable matching legal source was found. Try the exact Act, article, section or judgment title. No legal rule is inferred from missing records.'
    if exact_ref(question)==('Constitution','370'):
        normalized=[re.sub(r'\s+',' ',s.get('content','')) for s in sources]
        original=next((i for i,t in enumerate(normalized,1) if re.search(r'Temporary provisions with respect to the State of Jammu and Kashmir',t,re.I)),None)
        operative_matches=[i for i,t in enumerate(normalized,1)
                        if re.search(r'6th August,\s*2019',t,re.I)
                        and re.search(r'all clauses of (?:the )?said article 370 shall cease to be operative',t,re.I)
                        and re.search(r'All provisions of this Constitution, as amended from time to time, without any modifications or exceptions, shall apply to the State of Jammu and Kashmir',t,re.I)]
        operative=next((i for i in operative_matches if 'Declaration C.O. 273' in (sources[i-1].get('source_reference') or '')),None) or next(iter(operative_matches),None)
        if original and operative:
            return (f"**Article 370** was a temporary provision of the Indian Constitution that gave Jammu and Kashmir a special constitutional arrangement. [S{original}]\n\n"
                    "### What did it do?\n\n" +
                    (f"- It governed how the Constitution and laws made by Parliament applied to Jammu and Kashmir, originally limiting Parliament's legislative powers for the state. [S{original}]\n\n" if re.search(r"power of Parliament to make laws for the said State shall be limited to",normalized[original-1],re.I) else f"- It governed the constitutional arrangement for Jammu and Kashmir. [S{original}]\n\n") +
                    "### What changed in 2019?\n\n"
                    f"- From 6 August 2019, the earlier clauses ceased to operate, except for the replacement wording applying all provisions of the Indian Constitution without modifications or exceptions to Jammu and Kashmir. [S{operative}]\n\n"
                    f"**In simple words:** Article 370 originally provided a special constitutional arrangement. The 2019 declaration ended that arrangement and made the full Constitution applicable. [S{operative}]")
    if overview_act(question)=='IPC':
        ipc=next((i for i,s in enumerate(sources,1) if s.get('filename','').casefold()=='indian penal code' and s.get('source_reference')=='PDF page 1' and re.search(r'Indian Penal Code',s.get('content',''),re.I)),None)
        bns=next((i for i,s in enumerate(sources,1) if 'bharatiya nyaya sanhita' in s.get('filename','').casefold() and (s.get('source_reference') or '').startswith('Section 358 ·') and re.search(r'Indian Penal Code.*?repealed',s.get('content',''),re.I|re.S)),None)
        if ipc and bns:
            return (f"IPC stands for the Indian Penal Code, 1860. It was India's general criminal code, covering offences and punishments. [S{ipc}]\n\n"
                    f"The Bharatiya Nyaya Sanhita, 2023 (BNS) repealed the IPC under section 358, with savings for specified earlier matters. [S{bns}] "
                    "Which law applies depends on the dates and circumstances. Check the applicable provision and commencement date.")
    terms=set(words(question))
    exact=bool(exact_ref(question) or topic(question))
    excerpts=[]
    for i,s in enumerate(sources,1):
        body=s.get('content','')
        parts=sentences(complete_text(body))
        if exact or not parts:
            passage=trim(body,850)
        else:
            top=sorted(enumerate(parts),key=lambda item:(-len(terms & set(words(item[1]))),item[0]))[:2]
            passage=' '.join(p for _,p in sorted(top)) if top else body
            passage=trim(passage,650)
        heading=safe_md(s['filename'])
        locator=public_locator(s.get('source_reference'))
        if locator:heading+=' — '+safe_md(locator)
        excerpts.append(f"- **{heading}:** {safe_md(passage)} [S{i}]")
    return ('### Relevant legal source excerpts\n\n'+'\n\n'.join(excerpts)+
            '\n\nOpen the cited sources for the complete wording, amendments and context. These excerpts are not a determination of liability.')



def chat_answer(question,sources):
    """An economical, honestly extractive fallback, not a raw PDF dump.

    Full excerpts remain accessible in source cards. Specialized verified
    explanations (when available) can be returned even without the model.
    """
    result=answer(question,sources)
    if not result.startswith('### Relevant legal source excerpts'):
        return result
    lines=[]
    terms=set(words(question))
    for i,source in enumerate(sources,1):
        body=source.get('content','')
        # Remove standalone page headers and stray PDF glyphs only in the
        # rendered snippet; the full evidence and source locators stay intact.
        body=re.sub(r'^\s*(?:\d+\s+)?THE CONSTITUTION OF INDIA[^\n]*\n|^\s*APPENDIX\s+[IVX]+[^\n]*\n', '', body,flags=re.I|re.M)
        body=re.sub(r'[\uf000-\uf8ff]+','',body)
        parts=sentences(complete_text(body))
        if not parts:continue
        ranked=sorted(enumerate(parts),key=lambda x:(-len(terms & set(words(x[1]))),x[0]))
        snippet=trim(ranked[0][1],340)
        if not snippet:continue
        label=source.get('filename','Legal source')
        locator=public_locator(source.get('source_reference'))
        if locator:label+=' — '+locator
        lines.append(f"- **{safe_md(label)}:** {safe_md(snippet)} [S{i}]")
        if len(lines)>=3:break
    if not lines:return 'A matching legal source was found. Open Sources for the provision; a reliable plain-language explanation is not available.'
    return ('### Key source points\n\n'+'\n'.join(lines)+'\n\nA generated explanation is unavailable; open Sources for the complete provisions.')
