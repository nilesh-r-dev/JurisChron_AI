"""Shared retrieval: only owner-approved public library sources, never private cases.
The existing verified-session transaction is supplied by callers. No new grants.
"""
import re
from urllib.parse import urlsplit
from backend import cloud_catalog as catalog, cloud_hybrid as hybrid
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
# Keep legacy aliases and source identifiers while supporting catalogue titles.
LEGACY_ACTS=dict(ACTS)
for _key in catalog.CATALOG:
    _pattern=catalog.pattern(_key)
    if _pattern:
        ACTS[_key]=ACTS[_key]+'|'+_pattern if _key in ACTS else _pattern
LEGAL=re.compile(r'\b(?:law|legal|statute|act|section|article|rule|regulation|judgments?|precedents?|ipc|bns|bnss|crpc|cpc|bsa|constitution|court|contract|property dispute|bail|fundamental rights|penalty|punishment|cheque (?:dishonou?r|bounce)|traffic rules?|driving rules?|road traffic|motor vehicles?|fundamental duties|constitutional rights)\b|कायदा|कलम|धारा|न्यायालय',re.I)
NAMED_JUDGMENT=re.compile(r'\b[\w.]+\s+(?:v\.|vs\.?|versus)\s+[\w.]+',re.I)
FOLLOW=re.compile(r'\b(?:above|previous|again|simpler|simple way|that|this|why|explain more|tell more)\b',re.I)
NUMBER=r'([1-9][0-9]{0,2}(?:-?[a-z]){0,3})(?![a-z0-9])'
MARK=r'(?:sections?|sec\.?|articles?|art\.?|rules?|regulations?)'
REF_LIST=re.compile(MARK+r'\s*'+NUMBER+r'((?:\s*(?:,|and|or|&|versus|vs\.?)\s*'+NUMBER+r')*)',re.I)

# Accept copied citation labels with duplicated type prefixes. The NSS alias
# is deliberately restricted to a numbered reference to the 2023 code.
NSS_2023=re.compile(r"\bNSS\s*,?\s*2023\b",re.I)

def normalize_reference_query(q):
    q=re.sub(r"\b(?:sections?|sec\.?)\s+(?=(?:articles?|art\.?|sections?|sec\.?|rules?|regulations?)\s*\d)","",q,flags=re.I)
    q=re.sub(r"\b(articles?|rules?|regulations?)\s+(?=\1\s*\d)","",q,flags=re.I)
    if re.search(r"\b(?:sections?|sec\.?)\s*"+NUMBER,q,re.I):
        q=NSS_2023.sub("BNSS, 2023",q)
    return q

def reference_note(question,sources):
    ref=exact_ref(question)
    if (ref and ref[0]=='BNSS' and NSS_2023.search(question)
            and any(provision_sources(ref,sources))):
        return "Interpreting ‘NSS, 2023’ as Bharatiya Nagarik Suraksha Sanhita (BNSS), 2023."
    return ""

def with_reference_note(question,sources,answer):
    note=reference_note(question,sources)
    return note+'\n\n'+answer if note and note not in answer else answer

def listed_numbers(q):
    q=normalize_reference_query(q)
    result=[]
    for m in REF_LIST.finditer(q):
        result.append(m.group(1).upper().replace('-',''))
        if m.group(2):
            result.extend(n.upper().replace('-','') for n in re.findall(NUMBER,m.group(2),re.I))
    return list(dict.fromkeys(result))
PUBLIC_WHERE="""s.status='published' AND s.published_at IS NOT NULL
 AND s.studio_metadata->>'kind'='public_index' AND s.source_type IN ('law','judgment')
 AND NOT (COALESCE(s.studio_metadata->>'document_kind','')='rules' AND k.locator LIKE 'Rule %%')
 AND EXISTS(SELECT 1 FROM jc_cloud.workspace_admins a WHERE a.user_id=s.created_by)"""
SELECT="""SELECT s.id::text AS source_id,s.title AS filename,
 CASE WHEN s.studio_metadata->>'origin'='india_code_expansion_v1'
 AND (s.studio_metadata->'section_items'->>substring(k.locator from '^Section ([0-9A-Z]+) ·')) ~ '^[0-9a-f-]{36}$'
 THEN 'https://indiacode.gov.in/items/'||(s.studio_metadata->'section_items'->>substring(k.locator from '^Section ([0-9A-Z]+) ·'))
 ELSE s.source_url END AS source_url,s.source_type,
 s.edition_date::text AS edition_date,s.studio_metadata->>'catalogue_repealed' AS catalogue_repealed,k.chunk_no,k.locator AS source_reference,k.content
 FROM jc_cloud.knowledge_chunks k JOIN jc_cloud.knowledge_sources s ON s.id=k.source_id WHERE """

def official(url):
    try:
        u=urlsplit(url);h=u.hostname or ''
        return (u.scheme=='https' and not u.username and not u.password and u.port in (None,443)
                and (h.endswith('.gov.in') or h.endswith('.nic.in') or h in ('gov.in','nic.in')))
    except (ValueError,TypeError,AttributeError):return False

def act_names(q):
    q=normalize_reference_query(q)
    matched=catalog.matches(q)
    result=[key for key,_ in matched]
    for key,pattern in LEGACY_ACTS.items():
        for m in re.finditer(r'(?<!\w)(?:'+pattern+r')(?!\w)',q,re.I):
            short=catalog.normalize(m.group())
            # A longer, explicitly named statute wins over a legacy suffix,
            # e.g. Societies Registration Act vs Registration Act.
            if any(key!=other and (' '+short+' ') in (' '+alias+' ') for other,alias in matched):
                continue
            result.append(key);break
    return list(dict.fromkeys(result))

def exact_ref(q):
    """One unambiguous Indian Act/article. Never turn a bare Section into a guess."""
    q=normalize_reference_query(q)
    acts=act_names(q)
    refs=[]
    for a in acts:
        p=r'(?<!\w)(?:'+ACTS[a]+r')(?!\w)'
        for pat in (p+r'[ ,]*(?:(?:18|19|20)\d{2}\b[ ,]*)?(?:'+MARK+r'\s*)?'+NUMBER,
                    MARK+r'\s*'+NUMBER+r'\s*(?:of\s+(?:the\s+)?)?'+p):
            refs.extend((a,m.group(1).upper().replace('-','')) for m in re.finditer(pat,q,re.I) if not re.fullmatch(r'(?:18|19|20)\d{2}',m.group(1)) or re.search(MARK+r'\s*'+re.escape(m.group(1)),m.group(),re.I))
    explicit=listed_numbers(q)
    if len(acts)==1:
        key=acts[0]
        explicit_kind=re.search(r'\b(section|sec\.?|article|art\.?|rule|regulation)s?\s*'+NUMBER,q,re.I)
        if explicit_kind:
            kind=explicit_kind.group(1).lower()
            expected=catalog.label(key).lower()
            actual='section' if kind.startswith('sec') else 'article' if kind.startswith('art') else 'regulation' if kind.startswith('regulation') else 'rule'
            if actual!=expected:return False
        refs.extend((key,n) for n in explicit)
    elif not acts and re.search(r'\b(?:articles?|art\.?)\s*'+NUMBER,q,re.I) and not re.search(r'\b(?:sections?|sec\.?)\s*'+NUMBER,q,re.I):
        refs.extend(('Constitution',n) for n in explicit)
    refs=list(dict.fromkeys(refs))
    if len(refs)==1 and len(acts)<=1:return refs[0]
    if refs or explicit:return False
    return None

def reference_topics(q):
    """Resolve comparisons only where each statute is named or shared explicitly."""
    q=normalize_reference_query(q)
    # Verified narrow cross-code correspondence, not a general guessed mapping.
    # IPC 302 and BNS 103 share the official heading 'Punishment for murder'.
    if (set(act_names(q))=={'IPC','BNS'} and listed_numbers(q)==['302']
            and re.search(r'\b(?:corresponding|equivalent|replacement)\s+(?:BNS|Bharatiya Nyaya Sanhita)\b',q,re.I)):
        return [('IPC','302'),('BNS','103')]
    whole=exact_ref(q)
    if whole:return [whole]
    acts=act_names(q)
    if len(acts)>1:
        parts=re.split(r'\b(?:and|versus|vs\.?|compared (?:with|to))\b|;',q,flags=re.I)
        refs=[exact_ref(p) for p in parts]
        if len(parts)>1 and all(refs):
            return list(dict.fromkeys(refs))
        return []
    numbers=listed_numbers(q)
    if len(acts)==1:
        markers=re.findall(r'\b(sections?|sec\.?|articles?|art\.?|rules?|regulations?)\s*'+NUMBER,q,re.I)
        expected=catalog.label(acts[0]).lower()
        for marker,_ in markers:
            actual='section' if marker.lower().startswith('sec') else 'article' if marker.lower().startswith('art') else 'regulation' if marker.lower().startswith('regulation') else 'rule'
            if actual!=expected:return []
    if len(numbers)>1 and (len(acts)==1 or (not acts and re.search(r'\b(?:articles?|art\.?)\s*'+NUMBER,q,re.I) and not re.search(r'\b(?:sections?|sec\.?)\s*'+NUMBER,q,re.I))):
        return [(acts[0] if acts else 'Constitution',n) for n in numbers]
    return []

def canonical_question(act,number):
    names={'Constitution':'Constitution of India','ContractAct':'Indian Contract Act','TransferOfPropertyAct':'Transfer of Property Act','NegotiableInstrumentsAct':'Negotiable Instruments Act','LimitationAct':'Limitation Act','SpecialMarriageAct':'Special Marriage Act','HinduSuccessionAct':'Hindu Succession Act','SCSTAct':'SC ST Act','ArbitrationAct':'Arbitration Act','DomesticViolenceAct':'Domestic Violence Act','ITAct':'Information Technology Act','RTIAct':'Right to Information Act','NDPSAct':'NDPS Act','POCSOAct':'POCSO Act','LegalServicesAct':'Legal Services Authorities Act','SaleOfGoodsAct':'Sale of Goods Act'}
    name=names.get(act) or catalog.display(act) or re.sub(r'(?<=[a-z])(?=[A-Z])',' ',act)
    return catalog.label(act)+' '+number+' of '+name

def words(q):
    q=normalize_reference_query(q)
    for a in act_names(q):q=re.sub(r'(?<!\w)(?:'+ACTS[a]+r')(?!\w)',' ',q,flags=re.I)
    return list(dict.fromkeys(w.casefold() for w in re.findall(r'[^\W_]+',q,re.UNICODE)
                              if 2<=len(w)<=60 and w.casefold() not in STOP and w.casefold() not in QUERY_FILLER))[:12]

# Retrieval should match the subject, not instructions about answer length.
QUERY_FILLER=set("research analyze analyse analysis compare detailed detail details exactly exact elaborate describe definition define meaning means example examples briefly brief summary summarize summarise full form simple words language easy understand follow followup up information discuss explain list provide write answer clarify question versus vs judgement ruling verdict holding marathi hindi english".split())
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
    return bool(LEGAL.search(question) or NAMED_JUDGMENT.search(question) or act_names(question) or exact_ref(question) is not None or topic(question))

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

# A provision heading is not simply any number at the start of a line.
HEADING_PREFIX=r'^[ \t]*(?:[*†‡§\uf000-\uf8ff]+[ \t]*)?(?:[0-9]{1,2}\[[ \t]*)?'
HEADING=re.compile(HEADING_PREFIX+r'([1-9][0-9]{0,4}[A-Z]{0,3})[ \t]*\.[ \t]*',re.M|re.I)
HEADING_DASH=re.compile(r'[.\]”"’)]\s*[-–—―]+|\s[–—―]+\s*')
CONTENTS_LINE=re.compile(r'^\s*(?:[Aa][Rr][Rr][AaEe][Nn][Gg][Ee]?\s*[Mm][Ee][Nn][Tt]\s+OF\s+.*|(?:S\s*E\s*C\s*T\s*I\s*O\s*N\s*S|A\s*R\s*T\s*I\s*C\s*L\s*E\s*S)|(?:TABLE OF )?CONTENTS|(?:[A-Z ]*APPENDIX\s+[IVX]+)|LIST OF AMENDING ACTS|THE SCHEDULE|Description of suit.*Period of limitation)\s*$',re.I|re.M)
FOOTNOTE=re.compile(r'^\s*\d{1,2}\.\s*(?:Ins\.|Subs\.|Rep\.|Omitted|Substituted|Inserted|See\s|Vide\s|Added\s|Amended\s|Clause\s|The words\s|The figures\s)',re.I)
REPEALED=re.compile(r'^\s*\[[^\]\n]{0,180}(?:Repealed|Omitted)\.?\]',re.I)

def page_is_index(body):
    return bool(CONTENTS_LINE.search(body[:900]))

def provision_heading(text,m):
    # Use only the heading's first 320 chars, not another section's wording.
    tail=text[m.end():m.end()+320]
    nxt=HEADING.search(tail)
    if nxt:tail=tail[:nxt.start()]
    if FOOTNOTE.match(m.group()+tail):return False
    return bool(HEADING_DASH.search(tail) or REPEALED.match(tail))

def clean_pdf(text):
    """Remove standalone extraction furniture without altering legal wording."""
    text=re.sub(r'[\uf000-\uf8ff\u00ad]+','',str(text or ''))
    kept=[]
    for line in text.splitlines():
        stripped=line.strip()
        if not stripped:continue
        if re.fullmatch(r'\d{1,4}',stripped):continue
        if re.fullmatch(r'(?:\d+\s+)?THE CONSTITUTION OF INDIA(?:\s+\d+)?',stripped,re.I):continue
        if re.fullmatch(r'\(Part\s+[IVXLCDM]+[^)]*\)',stripped,re.I):continue
        # Do not drop amendment annotations: they may establish when a rule changed.
        kept.append(stripped)
    return '\n'.join(kept)

def provision_slice(text,number):
    if page_is_index(text):return None,None
    if corrupted_label({'content':text},number):return None,None
    headings=[m for m in HEADING.finditer(text) if provision_heading(text,m)]
    match=next((m for m in headings if m.group(1).upper().replace('-','')==number.upper()),None)
    # A PDF superscript can fuse with a section number, e.g. "266A" for
    # section 66A. Only correct it when the same page contains the matching
    # numbered footnote explicitly naming that section/article.
    note=None
    if not match:
        for m in headings:
            raw=m.group(1).upper().replace('-','')
            if not raw.endswith(number.upper()):continue
            prefix=raw[:-len(number)]
            if not re.fullmatch(r'[1-9]\d?',prefix):continue
            footnote=re.search(r'^\s*'+prefix+r'\.\s*(?:Section|Article)\s+'+re.escape(number)+r'\b[^\n]*(?:\n[^\n]*)?',text,re.I|re.M)
            if footnote:
                match=m;note=footnote.group().strip();break
    if not match:return None,None
    base=int(re.match(r'\d+',number).group())
    # Stop at a later actual heading; a sequential number above 30 is also
    # a safe boundary even when its own text is a brief heading only.
    end=next((m.start() for m in HEADING.finditer(text) if m.start()>match.start()
              and int(re.match(r'\d+',m.group(1)).group())>=base
              and (provision_heading(text,m) or (base>30 and int(re.match(r'\d+',m.group(1)).group())==base+1))),None)
    body=number+'. '+text[match.end():end]
    if note and note not in body:body+='\n'+note
    if len(clean_pdf(body))<25 and not REPEALED.search(text[match.end():]):return None,None
    return body,end

def corrupted_label(row,number):
    """Reject a labelled row whose apparent number is a fused superscript.
    The next independently numbered heading must actually be the lower
    suffix's successor, or a same-page footnote must explicitly say so."""
    headings=[m for m in HEADING.finditer(row['content']) if provision_heading(row['content'],m)]
    at=next((i for i,m in enumerate(headings) if m.group(1).upper().replace('-','')==number.upper()),None)
    if at is None:return False
    for cut in (1,2):
        suffix=number[cut:]
        if not re.fullmatch(NUMBER,suffix,re.I):continue
        if not re.fullmatch(r'[1-9]\d?',number[:cut]):continue
        b=int(re.match(r'\d+',suffix).group())
        if at+1<len(headings):
            next_no=headings[at+1].group(1).upper()
            next_base=int(re.match(r'\d+',next_no).group())
            if next_base==b and next_no>suffix or next_base==b+1:
                return True
    return False

def unlabelled_provision(c,act,number):
    """Recover missing locators from the exact approved statute, not other Acts."""
    sql_pattern=r'(?n)^[[:blank:]]*[[:punct:]†‡]*(?:[0-9]{1,2}\[?)?[[:blank:]]*'+re.escape(number)+r'[[:blank:]]*\.[[:blank:]]*'
    # Next page is the same approved source and a strictly adjacent page.
    # Used only when a real provision began before the page boundary.
    select=SELECT.replace('k.content\n FROM',"""k.content,
        (SELECT n.content FROM jc_cloud.knowledge_chunks n
         WHERE n.source_id=k.source_id AND n.chunk_no=k.chunk_no+1
           AND n.locator LIKE 'PDF page %%' LIMIT 1) AS next_content
         FROM""")
    c.execute(select+PUBLIC_WHERE+""" AND s.source_type='law'
        AND lower(s.studio_metadata->>'legacy_id')=lower(%s)
        AND k.locator LIKE 'PDF page %%' AND k.content ~* %s
        ORDER BY k.chunk_no LIMIT 48""",(act+'.pdf',sql_pattern))
    result=[]
    for row in c.fetchall():
        if not official(row.get('source_url')):continue
        body,end=provision_slice(row['content'],number)
        page=re.fullmatch(r'PDF page (\d+)',row['source_reference'] or '')
        if not body or not page:continue
        label=catalog.label(act)+' '+number
        r={k:v for k,v in row.items() if k!='next_content'}
        result.append(dict(r,content=body,source_reference=label+' · PDF page '+page.group(1)))
        # A continuation does not become an entire unrelated page. Keep its
        # original page citation, stop at the next actual section/schedule.
        nxt=row.get('next_content')
        if end is None and nxt and not page_is_index(nxt) and len(clean_pdf(body))<4200:
            boundary=next((m.start() for m in HEADING.finditer(nxt) if provision_heading(nxt,m)),None)
            continuation=clean_pdf(nxt[:boundary])
            if len(continuation)>=45:
                result.append(dict(r,chunk_no=row['chunk_no']+1,content=nxt[:boundary],
                                   source_reference=label+' · PDF page '+str(int(page.group(1))+1)))
        # First actual heading, not a later duplicate quotation.
        break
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

def named_judgment_rows(c,terms):
    """For a precise case title, retain the opening and concluding pages,
    rather than assuming the first keyword hit contains the actual holding."""
    if len(terms)<2:return []
    sql="""WITH ranked AS ("""+SELECT+PUBLIC_WHERE+"""
        AND s.source_type='judgment' AND k.locator LIKE 'PDF page %%'
        AND to_tsvector('simple',s.title) @@ plainto_tsquery('simple',%s)
        ) SELECT * FROM (
          SELECT ranked.*,row_number() OVER(PARTITION BY source_id ORDER BY chunk_no) AS first_rank,
             row_number() OVER(PARTITION BY source_id ORDER BY chunk_no DESC) AS last_rank
          FROM ranked
        ) p WHERE first_rank<=2 OR last_rank<=3
        ORDER BY source_id,CASE WHEN first_rank=1 THEN 0 ELSE 1 END,last_rank ASC LIMIT 8"""
    c.execute(sql,(' '.join(terms),))
    return [dict(r) for r in c.fetchall()]

def search(c,question,mode='all',*,_expanded=False):
    """Return source dictionaries with public source identity, not document IDs."""
    ref=exact_ref(question) if mode!='judgment' else None
    if ref is False:return []
    terms=words(question)
    if mode!='law' and ref is None and NAMED_JUDGMENT.search(question):
        named=named_judgment_rows(c,terms)
        matched=[dict(r,source_kind='public_judgment',
                      page_no=int(re.search(r'PDF page (\d+)',r['source_reference']).group(1)),
                      content=('…'+r['content'][-1800:] if r.get('last_rank',9)<=3 and len(r['content'])>1800 else clip(r['content'],terms)))
                 for r in named if official(r.get('source_url')) and clean_pdf(r.get('content'))
                 and re.fullmatch(r'PDF page \d+',r.get('source_reference') or '')]
        if matched:
            for r in matched:
                for key in ('source_type','first_rank','last_rank'):r.pop(key,None)
            return matched
        if mode=='all':mode='judgment'
    overview=overview_act(question) if mode!='judgment' and ref is None else None
    mapped=topic(question) if mode!='judgment' and ref is None else None
    params=[]
    sql=SELECT+PUBLIC_WHERE
    if ref:
        act,number=ref
        label=catalog.label(act)
        sql+=" AND s.source_type='law' AND lower(s.studio_metadata->>'legacy_id')=lower(%s) AND (k.locator LIKE %s OR (s.studio_metadata->>'origin'='india_code_expansion_v1' AND k.locator LIKE %s)) ORDER BY CASE WHEN s.studio_metadata->>'origin'='india_code_expansion_v1' THEN 0 ELSE 1 END,k.chunk_no LIMIT 12"
        params=[act+'.pdf',label+' '+number+' · PDF page %',label+' '+number+' · India Code%']
    elif mapped:
        act,numbers=mapped
        sql+=" AND s.source_type='law' AND lower(s.studio_metadata->>'legacy_id')=lower(%s) AND (k.locator LIKE ANY(%s) OR (s.studio_metadata->>'origin'='india_code_expansion_v1' AND k.locator LIKE ANY(%s))) ORDER BY CASE WHEN s.studio_metadata->>'origin'='india_code_expansion_v1' THEN 0 ELSE 1 END,k.chunk_no LIMIT 24"
        params=[act+'.pdf',['Section '+n+' · PDF page %' for n in numbers],['Section '+n+' · India Code%' for n in numbers]]
    elif overview:
        # Retrieve the Act's own introduction rather than a table of contents
        # or a title-only first page. Keep the first substantive page.
        sql+=" AND s.source_type='law' AND ((lower(s.studio_metadata->>'legacy_id')=lower(%s) AND ((k.locator LIKE 'PDF page %%' AND k.content ~* 'BE[[:space:]]+it[[:space:]]+enacted|An[[:space:]]+Act[[:space:]]+to|WE,[[:space:]]+THE[[:space:]]+PEOPLE[[:space:]]+OF[[:space:]]+INDIA') OR (s.studio_metadata->>'origin'='india_code_expansion_v1' AND (k.locator='Preamble · India Code' OR k.locator LIKE 'Section 1 · India Code%%' OR k.locator LIKE 'Rule 1 · India Code%%' OR k.locator LIKE 'Section 2 · India Code%%' OR k.locator LIKE 'Rule 2 · India Code%%'))))"
        params=[overview+'.pdf']
        if overview=='IPC':
            sql+=" OR (lower(s.studio_metadata->>'legacy_id')='bns.pdf' AND k.locator LIKE 'Section 358 · PDF page %%')"
        sql+=") ORDER BY CASE WHEN lower(s.studio_metadata->>'legacy_id')=lower(%s) THEN 0 ELSE 1 END,k.chunk_no LIMIT 4"
        params.append(overview+'.pdf')
    else:
        if not terms:return []
        # AND first: no arbitrary single-word matches to a multi-word question.
        # Search page text and named judgments (titles can be absent from later pages).
        # Separate the indexed chunk match from the judgment-title match.
        # The old cross-table OR forced a nested scan over virtually every
        # statute passage. Materialize matching keys, then apply the same
        # owner-approved public source filter before any content is returned.
        joined=' '.join(terms)
        cte="WITH matching_chunks AS MATERIALIZED (SELECT source_id,chunk_no FROM jc_cloud.knowledge_chunks WHERE search_vector @@ plainto_tsquery('simple',%s)"
        params=[joined]
        if mode!='law':
            cte+=" UNION SELECT k.source_id,k.chunk_no FROM jc_cloud.knowledge_sources s JOIN jc_cloud.knowledge_chunks k ON k.source_id=s.id WHERE "+PUBLIC_WHERE+" AND s.source_type='judgment' AND to_tsvector('simple',s.title) @@ plainto_tsquery('simple',%s)"
            params.append(joined)
        cte+=") "
        sql=cte+sql.replace("FROM jc_cloud.knowledge_chunks k JOIN", "FROM matching_chunks m JOIN jc_cloud.knowledge_chunks k ON k.source_id=m.source_id AND k.chunk_no=m.chunk_no JOIN",1)
        sql+=" AND (k.locator LIKE 'PDF page %%' OR (s.studio_metadata->>'origin'='india_code_expansion_v1' AND k.locator LIKE '%% · India Code%%'))" 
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
    # Discard empty page fragments and non-official links before deciding
    # whether a labelled provision was found.
    rows=[r for r in rows if official(r.get('source_url')) and clean_pdf(r.get('content')) and
          (is_structured(r) or not page_is_index(r['content'])) and (not ref or is_structured(r) or not corrupted_label(r,ref[1]))]
    ni138=(ref==('NegotiableInstrumentsAct','138') or mapped==('NegotiableInstrumentsAct',('138',)))
    if not rows and ni138:
        c.execute(SELECT+PUBLIC_WHERE+""" AND s.source_type='law'
            AND lower(s.studio_metadata->>'legacy_id')='negotiableinstrumentsact.pdf'
            AND k.locator='PDF page 28' AND k.content ~ %s ORDER BY k.chunk_no LIMIT 1""",
            (r'(?in)^[[:space:]]*138[.][[:space:]]+Dishonour of cheque',))
        rows=c.fetchall()
    if ref and rows:
        # Do not mix different editions of an Act in a single exact answer.
        first=rows[0]['source_id']
        rows=[r for r in rows if r['source_id']==first][:5]
    if not rows and ref and ref[0] in LEGACY_ACTS:
        rows=unlabelled_provision(c,*ref)
    if not rows and ref and catalog.label(ref[0])=='Rule':
        c.execute(SELECT+PUBLIC_WHERE+""" AND s.source_type='law'
            AND lower(s.studio_metadata->>'legacy_id')=lower(%s)
            AND k.locator LIKE 'PDF page %%'
            AND k.content ~* %s
            ORDER BY k.chunk_no LIMIT 5""",(ref[0]+'.pdf',r'(?n)^[[:blank:]]*(?:[0-9]{1,2}\[)?'+re.escape(ref[1])+r'[[:blank:]]*[.][[:blank:]]*[[:alpha:]]'))
        # An exact heading could be reused in a schedule. Admit only a unique
        # page and do not relabel it with an unverified provision number.
        candidates=[r for r in c.fetchall() if official(r.get('source_url')) and not page_is_index(r['content'])]
        if len(candidates)==1:
            r=dict(candidates[0]);r['content']='Unverified rule heading — confirm against the original PDF.\n'+r['content'];rows=[r]
    if mapped:
        # A mapped overview must cover every available provision, not just
        # whichever one happens to have the first eight indexed chunks.
        label='Article' if mapped[0]=='Constitution' else 'Section'
        groups=[]
        for n in mapped[1]:
            matched=[r for r in rows if (r['source_reference'] or '').startswith(label+' '+n+' ·')]
            # Preserve the existing specially verified NI page.
            if matched:
                first=matched[0]['source_id'];matched=[r for r in matched if r['source_id']==first]
            if ni138 and not matched:matched=rows
            if not matched:matched=unlabelled_provision(c,mapped[0],n)
            groups.append(matched)
        rows=[group[i] for i in range(3) for group in groups if i<len(group)][:8]
    # The original text alone is misleading for Article 370. Include the
    # operative declaration from this same approved official source.
    if ref==('Constitution','370'):
        rows=list(rows)+article_370_declaration(c)
    # Match inflections and alternative phrasings only if the exact query found
    # nothing. Require at least two terms and a majority of meaningful terms;
    # never invent a match to a missing exact Act/section.
    if not rows and not ref and not mapped and not overview and len(terms)>=2:
        # Narrow to the strongest indexed lexical candidates before costly
        # English normalization. Compute the stem vector and coverage only
        # once per candidate. The bounded fallback may omit weak matches;
        # never claim absence of a legal rule from a missing search result.
        joined=' OR '.join(terms)
        threshold=max(2,(len(terms)*2+2)//3)
        # Rank narrow keys first; defer PDF body and section-link metadata
        # until after the indexed candidate limit. This reduces sort width
        # and avoids extracting section URLs for thousands of weak hits.
        sql="""WITH matching_chunks AS MATERIALIZED (
            SELECT source_id,chunk_no,locator,
                   ts_rank_cd(search_vector,websearch_to_tsquery('simple',%s),32) AS lexical_rank
            FROM jc_cloud.knowledge_chunks
            WHERE search_vector @@ websearch_to_tsquery('simple',%s)
            ), candidates AS MATERIALIZED (
            SELECT k.source_id,k.chunk_no,k.lexical_rank
            FROM matching_chunks k JOIN jc_cloud.knowledge_sources s ON s.id=k.source_id
            WHERE """+PUBLIC_WHERE+""" AND (k.locator LIKE 'PDF page %%' OR (s.studio_metadata->>'origin'='india_code_expansion_v1' AND k.locator LIKE '%% · India Code%%'))"""
        params=[joined,joined]
        if mode in ('law','judgment'):sql+=' AND s.source_type=%s';params.append(mode)
        elif re.search(r'\b(judgments?|precedents?|case law)\b',question,re.I):sql+=" AND s.source_type='judgment'"
        acts=act_names(question)
        if acts and mode!='judgment':
            sql+=" AND (s.source_type='judgment' OR lower(s.studio_metadata->>'legacy_id')=ANY(%s))"
            params.append([a.lower()+'.pdf' for a in acts])
        projected=SELECT.replace("k.content\n FROM","k.content,m.lexical_rank\n FROM",1)
        projected=projected.replace("FROM jc_cloud.knowledge_chunks k JOIN","FROM candidates m JOIN jc_cloud.knowledge_chunks k ON k.source_id=m.source_id AND k.chunk_no=m.chunk_no JOIN",1)
        sql+=""" ORDER BY lexical_rank DESC,k.source_id,k.chunk_no LIMIT 240),
            projected AS MATERIALIZED ("""+projected+PUBLIC_WHERE+"""),
            normalized AS MATERIALIZED (SELECT projected.*,to_tsvector('english',content || ' ' || filename) AS stem_vector FROM projected),
            scored AS MATERIALIZED (SELECT normalized.*,(SELECT count(*) FROM unnest(%s::text[]) AS q(term)
              WHERE stem_vector @@ plainto_tsquery('english',q.term) AND numnode(plainto_tsquery('english',q.term))>0) AS coverage FROM normalized)
            SELECT source_id,filename,source_url,source_type,edition_date,catalogue_repealed,chunk_no,source_reference,content
            FROM scored WHERE coverage >= %s ORDER BY coverage DESC,lexical_rank DESC,source_id,chunk_no LIMIT 24"""
        params.extend([terms,threshold])
        c.execute(sql,tuple(params))
        rows=c.fetchall()
    # On a missing broad topic, allow one curated equivalent formulation.
    # Exact or named references never broaden; the same SQL permission and
    # source-type filters apply to the retry.
    if not rows and not _expanded and ref is None and not mapped and not overview and not act_names(question) and not re.search(r'\d',question) and not NAMED_JUDGMENT.search(question):
        alternative=hybrid.equivalent_query(question)
        if alternative:
            return search(c,alternative,mode,_expanded=True)
    if not ref and not mapped and not overview and terms:
        rows=hybrid.rank_public([r for r in rows if official(r.get('source_url')) and (is_structured(r) or not page_is_index(r['content']))],question,terms)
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
        r['content']=r['content'][:5500] if ref and is_structured(r) else clip(r['content'],terms,bool(ref or mapped))
        match=re.search(r'PDF page (\d+)',r['source_reference'] or '')
        r['page_no']=int(match.group(1)) if match else None
        out.append(r)
    # When explaining a specific IPC provision, also retrieve the approved
    # repeal/savings provision if present. Never replace an absent IPC section
    # with an unrelated source or infer current applicability.
    repeal={'IPC':'BNS Section 358','CrPC':'BNSS Section 531','IEA':'BSA Section 170'}
    old_act=ref[0] if ref else overview
    if old_act in repeal and out and not (old_act=='IPC' and overview=='IPC'):
        out.extend(search(c,repeal[old_act],'law')[:max(0,8-len(out))])
    if ref and ref[0]=='DPDPRules' and ref[1]!='1' and out:
        c.execute(SELECT+PUBLIC_WHERE+""" AND s.source_type='law'
            AND s.studio_metadata->>'legacy_id'='DPDPRules.pdf'
            AND s.studio_metadata->>'document_kind'='verified_rules'
            AND k.locator LIKE 'Rule 1 · India Code%%'
            ORDER BY k.chunk_no LIMIT 1""",())
        for row in c.fetchall():
            r=dict(row)
            if not official(r.get('source_url')):continue
            r['source_kind']='public_'+r.pop('source_type')
            r['content']=clip(r['content'],[],True)
            r['page_no']=None;out.append(r)
    if ref and ref[0]=='IC_c058fa9feaf04ca398f13443b087bca9' and out:
        c.execute(SELECT+PUBLIC_WHERE+""" AND s.source_type='law'
            AND s.studio_metadata->>'legacy_id'='DPDPCommencement.pdf'
            AND k.locator LIKE 'PDF page %%'
            AND k.content ~* 'appoints|appoint|come into force|commencement'
            ORDER BY k.chunk_no LIMIT 2""",())
        for row in c.fetchall():
            r=dict(row)
            if not official(r.get('source_url')):continue
            r['source_kind']='public_'+r.pop('source_type')
            r['content']=clip(r['content'],[],True)
            r['page_no']=None
            out.append(r)
    return out[:8]

def is_structured(row):
    return bool(re.search(r' · India Code(?: · PDF page \d+)?(?: · part \d+)?$',str(row.get('source_reference') or '')))

def public_locator(reference):
    """Short public citation label; never modify stored retrieval metadata."""
    return re.sub(r'(?:\s*[·—–,:-]\s*)?(?:India Code(?:\s*·\s*PDF\s+page\s+\d+)?|\bPDF\s+page\s+\d+)(?:\s*·\s*part\s+\d+)?\s*$', '', str(reference or ''), flags=re.I).strip()

def clean_generated(text):
    """Normalize obvious extraction artifacts, not factual legal content."""
    text=re.sub(r'[\uf000-\uf8ff\u00ad]+','',str(text or ''))
    kept=[]; seen=set()
    for line in text.splitlines():
        v=line.strip()
        if re.fullmatch(r'(?:\d+\s+)?THE CONSTITUTION OF INDIA(?:\s+\([^)]*\))?',v,re.I):continue
        if re.fullmatch(r'(?:PDF\s+)?Page\s+\d+(?:\s+of\s+\d+)?',v,re.I):continue
        if re.fullmatch(r'(?:\*\*)?(?:From your saved knowledge|Relevant legal source excerpts|Text from the indexed library)(?:\*\*)?[: ]*',v,re.I):continue
        key=re.sub(r'\s+',' ',v).casefold()
        if len(key)>55 and key in seen:continue
        if len(key)>55:seen.add(key)
        kept.append(line)
    return '\n'.join(kept).strip()

def acceptable_explanation(text,sources,question):
    """Reject large verbatim dumps, except an explicit request for exact text.
    This is a format check, not proof that every model claim is legally correct."""
    if re.search(r'\b(?:verbatim|exact (?:wording|text)|full (?:wording|text)|quote (?:the |this )?(?:article|section|provision))\b',question,re.I):
        return True
    answer_tokens=re.findall(r'[^\W_]+',text.casefold())
    if len(answer_tokens)<65 or not sources:return True
    # Measure coverage by long exact-source sequences; ordinary legal terms
    # and short direct quotations do not trigger this check.
    shingles=set()
    n=12
    for source in sources:
        tokens=re.findall(r'[^\W_]+',source.get('content','').casefold())
        shingles.update(tuple(tokens[i:i+n]) for i in range(max(0,len(tokens)-n+1)))
    copied=set()
    for i in range(len(answer_tokens)-n+1):
        if tuple(answer_tokens[i:i+n]) in shingles:copied.update(range(i,i+n))
    return len(copied)/len(answer_tokens)<0.72

def repeal_notice(question,sources):
    """Evidence-backed status note when a question concerns a replaced code."""
    asked=act_names(question)
    by_act={'IPC':('Bharatiya Nyaya Sanhita','358','Indian Penal Code'),
            'CrPC':('Bharatiya Nagarik Suraksha Sanhita','531','Code of Criminal Procedure'),
            'IEA':('Bharatiya Sakshya Adhiniyam','170','Indian Evidence Act')}
    notices=[]
    for act,(successor,number,old) in by_act.items():
        if act not in asked:continue
        for i,source in enumerate(sources,1):
            if (source.get('filename','').split(',')[0].casefold()==successor.casefold()
                and (source.get('source_reference') or '').startswith('Section '+number+' ·')
                and re.search(re.escape(old)+r'.{0,120}\bis hereby repealed\b',re.sub(r'\s+',' ',source.get('content','')),re.I)):
                notices.append(f'{old} was repealed by section {number} of the {successor}, subject to the applicable savings provisions. [S{i}]')
                break
    return ' '.join(notices)

def omission_notice(question,sources):
    ref=exact_ref(question)
    if not ref:return ''
    label=catalog.label(ref[0])+' '+ref[1]
    for i,source in enumerate(sources,1):
        if not (source.get('source_reference') or '').startswith(label+' ·'):continue
        body=clean_pdf(source.get('content',''))
        # Requires an annotation at the provision's own heading, not a
        # mention of another omitted provision elsewhere in the page.
        m=re.match(r'^(?:\d{1,2}\[)?'+re.escape(ref[1])+r'\s*\.\s*\[(?P<title>[^\]\n]{1,240})\]\s*[.\-—–―]*\s*(?P<note>(?:Omitted\b|Repealed\b|Rep\.)[^\n]*(?:\n[^\n]*)?)?',body,re.I)
        if not m:continue
        title=m.group('title').strip()
        note=m.group('note') or ''
        if not (re.fullmatch(r'(?:Omitted|Repealed)\.?',title,re.I) or note):continue
        status='repealed' if re.search(r'\brepealed\b|^Rep\.',title+' '+note,re.I) else 'omitted'
        result=f'**{label}** is marked {status} in the retrieved version of the {safe_md(source["filename"])}. It should not be presented as an operative provision. [S{i}]'
        if note:result+='\n\n'+format_status_note(note,i)
        if re.search(r'\bstruck down\b',body,re.I):
            annotation=re.search(r'^[^\n]*\bstruck down\b[^\n]*(?:\n[^\n]*)?',body,re.I|re.M)
            if annotation:result+='\n\n'+format_status_note(annotation.group(),i)
        return result
    return ''

def format_status_note(text,i):
    return 'The source notes: '+safe_md(trim(text,400))+f' [S{i}]'

def answer(question,sources):
    if not sources:
        if exact_ref(question) is False and not reference_topics(question):return 'Specify the Act and section, or ask about one provision at a time.'
        return 'No reliable matching legal source was found. Try the exact Act, article, section or judgment title. No legal rule is inferred from missing records.'
    omitted=omission_notice(question,sources)
    if omitted:return omitted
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
        ipc=next((i for i,s in enumerate(sources,1) if s.get('filename','').casefold()=='indian penal code' and re.search(r'Indian Penal Code',s.get('content',''),re.I)),None)
        bns=next((i for i,s in enumerate(sources,1) if 'bharatiya nyaya sanhita' in s.get('filename','').casefold() and (s.get('source_reference') or '').startswith('Section 358 ·') and re.search(r'Indian Penal Code.*?repealed',s.get('content',''),re.I|re.S)),None)
        if ipc and bns:
            return (f"IPC stands for the Indian Penal Code, 1860. It was India's general criminal code, covering offences and punishments. [S{ipc}]\n\n"
                    f"The Bharatiya Nyaya Sanhita, 2023 (BNS) repealed the IPC under section 358, with savings for specified earlier matters. [S{bns}] "
                    "Which law applies depends on the dates and circumstances. Check the applicable provision and commencement date.")
    terms=set(words(question))
    exact=bool(exact_ref(question) or topic(question))
    excerpts=[];seen=set()
    for i,s in enumerate(sources,1):
        body=clean_pdf(s.get('content',''))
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
        key=re.sub(r'\s+',' ',passage).casefold()
        if not key or key in seen:continue
        seen.add(key)
        excerpts.append(f"- **{heading}:** {safe_md(passage)} [S{i}]")
    return ('### Relevant legal source excerpts\n\n'+'\n\n'.join(excerpts)+
            '\n\nOpen the cited sources for the complete wording, amendments and context. These excerpts are not a determination of liability.')



def provision_sources(ref,sources):
    """Only the requested provision from a matching approved official statute."""
    act,number=ref
    label=catalog.label(act)+' '+number
    for i,source in enumerate(sources,1):
        if (source.get('source_kind')=='public_law'
                and official(source.get('source_url'))
                and act_names(source.get('filename',''))==[act]
                and (source.get('source_reference') or '').startswith(label+' ·')):
            body=re.sub(r"\s+"," ",clean_pdf(source.get('content','').replace(r"\n"," "))).strip()
            yield i,body

def plain_provision(question,sources,followup=None):
    """Small, evidence-checked offline explanations; no invented provisions.

    Each explanation is conditional on the actual words of the approved
    matching provision. Missing or changed wording uses extractive fallback.
    """
    ref=exact_ref(question)
    if not ref or re.search(r'\b(?:verbatim|exact (?:wording|text)|full (?:wording|text)|quote (?:the |this )?(?:article|section|provision))\b',question,re.I):return ''
    detailed=bool(followup or re.search(r"\b(?:detail|details|example|examples|more|elaborate)\b",question,re.I))
    for i,body in provision_sources(ref,sources):
        def has(*phrases):
            return all(re.search(p,body,re.I) for p in phrases)
        cite=f' [S{i}]'
        if ref==('Constitution','21') and has(r'Protection of life and personal liberty',r'No person shall be deprived of his life or personal liberty except according to procedure established by law'):
            result=("### Article 21 — Right to life and personal liberty\n\n"
                    "Article 21 protects every person’s life and personal liberty. The State cannot deprive a person of these except through a procedure established by law."+cite+
                    "\n\n**In simple words:** Government authorities cannot take away your liberty arbitrarily; they must follow the legal process."+cite)
            if detailed:
                result+="\n\n**Example:** If authorities detain a person, the detention must follow a lawful procedure. Article 21 does not say that every detention is prohibited; the legal procedure matters."+cite
            return result
        if ref==('BNSS','3') and has(r'Construction of references',r'Judicial Magistrate of the first class',r'Judicial Magistrate of the second class'):
            result=("### BNSS, 2023 — Section 3: Construction of references\n\n"
                    "This section explains how references to magistrates in the Sanhita are to be understood, unless the context requires otherwise. It distinguishes references to first-class and second-class judicial magistrates."+cite)
            if has(r'(?:appreciation or shifting|assessment) of evidence',r'Executive Magistrate',r'granting of a licence'):
                result+="\n\nIt also distinguishes judicial functions, such as assessing evidence, from administrative or executive functions, such as granting licences, when other laws assign functions to magistrates."+cite
                if detailed:result+="\n\n**Example:** Assessing evidence in a judicial proceeding and granting an administrative licence are different types of functions. Section 3 helps identify which kind of magistrate should perform them."+cite
            return result
        if ref==('BNSS','33') and has(r'Public to give information of certain offences',r'aware of the commission of',r'intention of any other person to commit',r'nearest Magistrate or police officer',r'forthwith',r'Bharatiya Nyaya Sanhita'):
            result=("### BNSS, 2023 — Section 33: Duty to report certain offences\n\n"
                    "A person who knows that one of the Bharatiya Nyaya Sanhita offences listed in this section has been committed, or that someone intends to commit one, must promptly inform the nearest magistrate or police officer."+cite+
                    "\n\n**Important:** This duty concerns the offences specifically listed in the provision, not every possible offence."+cite)
            if detailed and has(r'(?:outside|out of) India',r'if committed in India'):
                result+="\n\nThe section also explains how an act outside India is treated if it would constitute the relevant offence in India."+cite
            return result
        if ref==('BNSS','35') and has(r'When police may arrest without warrant',r'without an order from a Magistrate and without a warrant'):
            result=("### BNSS, 2023 — Section 35: Arrest without a warrant\n\n"
                    "This section specifies circumstances in which police may arrest someone without first obtaining a magistrate’s order or an arrest warrant. It does not give unlimited power to arrest."+cite)
            if has(r'seven years',r'reason to believe',r'arrest is necessary'):
                result+="\n\nFor the category of cognizable offences punishable by up to seven years covered by subsection (1)(b), the officer must have reason to believe the person committed the offence and be satisfied that arrest is necessary under the listed conditions."+cite
            if has(r'record while making such arrest',r'reasons in writing'):
                result+=" For an arrest under that clause, the officer must record the reasons in writing."+cite
            if has(r'record the reasons in writing for not making the arrest',r'issue a notice directing the person'):
                result+=" The section also requires written reasons for non-arrest where arrest is not required under subsection (1) and provides for a notice to appear in the circumstances specified in subsection (3)."+cite
            if detailed and has(r'proper investigation',r'causing the evidence',r'prevent'):
                result+="\n\n**Why necessity matters:** The listed reasons include preventing further offending, ensuring proper investigation and protecting evidence. Other categories and safeguards appear in the full provision."+cite
            return result
    return ''

def verified_comparison(question,sources):
    refs=reference_topics(question)
    if set(refs)!={('IPC','302'),('BNS','103')}:return ''
    verified={}
    for act,number in refs:
        for index,body in provision_sources((act,number),sources):
            if re.search(r'punishment for murder',body,re.I) and re.search(r'death\s*,?\s+or',body,re.I) and re.search(r'imprisonment for life',body,re.I) and re.search(r'liable to fine',body,re.I):
                verified[act]=(index,body)
                break
    if set(verified)!={'IPC','BNS'}:return ''
    a,_=verified['IPC'];b,body=verified['BNS']
    text=(f'**IPC Section 302:** The former penal code prescribed death or life imprisonment, along with liability to a fine, for murder. [S{a}]\n\n'
          f'**BNS Section 103(1):** The corresponding provision prescribes the same basic punishment. [S{b}]')
    if re.search(r'group of five or more persons acting in concert',body,re.I) and re.search(r'personal belief',body,re.I):
        text+=f'\n\n**Additional provision:** Section 103(2) separately addresses murder by a group of five or more acting together on specified grounds including caste, race or personal belief. [S{b}]'
    return text+'\n\nWhich code applies depends on the relevant dates, commencement and repeal/savings provisions.'

def localized_traffic(question,sources):
    """Small source-verified Marathi/Hindi overview, not general machine translation."""
    if not topic(question) or topic(question)[0]!='MotorVehiclesAct':return ''
    language=re.search(r'\b(?:in|into)\s+(marathi|hindi)\b',question,re.I)
    if not language:return ''
    mr=language[1].lower()=='marathi'
    rules=(
        ('112',r'limits? of speed|maximum speed','निर्धारित वेगमर्यादेचे पालन करा.','निर्धारित गति सीमा का पालन करें।'),
        ('119',r'traffic signs','वाहतूक चिन्हे व संकेत पाळा.','यातायात संकेतों का पालन करें।'),
        ('129',r'protective headgear','दुचाकीवरील हेल्मेटसंबंधी नियम पाळा.','दोपहिया वाहन पर हेलमेट संबंधी नियमों का पालन करें।'),
        ('185',r'driving by a drunken person|under the influence','मद्य किंवा अमली पदार्थांच्या प्रभावाखाली वाहन चालवू नका.','शराब या नशीले पदार्थों के प्रभाव में वाहन न चलाएँ।'),
        ('194B',r'safety belts?|seat belt','सीट बेल्टसंबंधी नियम पाळा.','सीट बेल्ट संबंधी नियमों का पालन करें।'),
    )
    lines=[]
    for number,pattern,marathi,hindi in rules:
        for i,body in provision_sources(('MotorVehiclesAct',number),sources):
            if re.search(pattern,body,re.I):
                lines.append(f'- {marathi if mr else hindi} ({ "कलम" if mr else "धारा"} {number}) [S{i}]')
                break
    if not lines:return ''
    head='### भारतीय वाहतूक नियम — सोप्या मराठीत' if mr else '### भारतीय यातायात नियम — सरल हिंदी में'
    intro='मोटार वाहन अधिनियमातील उपलब्ध स्रोतांवर आधारित मुख्य नियम:' if mr else 'मोटर वाहन अधिनियम के उपलब्ध स्रोतों पर आधारित मुख्य नियम:'
    end='पूर्ण नियम, अपवाद आणि स्थानिक सूचना जाणून घेण्यासाठी मूळ स्रोत तपासा.' if mr else 'पूरे नियम, अपवाद और स्थानीय निर्देश जानने के लिए मूल स्रोत देखें।'
    return head+'\n\n'+intro+'\n\n'+'\n'.join(lines)+'\n\n'+end

def chat_answer(question,sources,followup=None):
    """An economical, honestly extractive fallback, not a raw PDF dump.

    Full excerpts remain accessible in source cards. Specialized verified
    explanations (when available) can be returned even without the model.
    """
    if not re.search(r'\b(?:verbatim|exact (?:wording|text)|full (?:wording|text)|quote)\b',question,re.I):
        special=verified_comparison(question,sources) or localized_traffic(question,sources)
        if special:return special
    result=answer(question,sources)
    if not result.startswith('### Relevant legal source excerpts'):
        return with_reference_note(question,sources,result)
    if re.search(r'\b(?:verbatim|exact (?:wording|text)|full (?:wording|text)|quote (?:the |this )?(?:article|section|provision))\b',question,re.I):
        return with_reference_note(question,sources,result)
    explained=plain_provision(question,sources,followup)
    if explained:return with_reference_note(question,sources,explained)
    # For other exact provisions, identify the official subject heading and
    # show only bounded complete sentences in their original order. This is
    # explicitly source wording, not a manufactured paraphrase or legal advice.
    ref=exact_ref(question)
    if ref:
        for i,body in provision_sources(ref,sources):
            heading=re.match(r"^"+re.escape(ref[1])+r"\.\s+([^.—–]{4,180})[.](?:\s*[-—–]+)?\s*",body,re.I)
            if not heading:continue
            title=heading.group(1).strip()
            if not re.search(r'[A-Za-z]',title):continue
            remaining=body[heading.end():].strip()
            snippets=[x for x in sentences(complete_text(remaining)) if 40<=len(x)<=850 and x.endswith(('.', '?', '!'))]
            if not snippets:continue
            count=3 if followup or re.search(r'\b(?:detail|details|more)\b',question,re.I) else 1
            name=catalog.display(ref[0]) or sources[i-1]['filename']
            label=catalog.label(ref[0])+' '+ref[1]
            text=f'### {safe_md(name)} — {label}\n\n**Subject:** {safe_md(title)}. [S{i}]\n\n**Key wording:**\n\n'
            text+='\n\n'.join('- '+safe_md(x)+f' [S{i}]' for x in snippets[:count])
            note=repeal_notice(question,sources)
            if note:text+='\n\n**Legal status:** '+note
            text+='\n\nOpen Sources for the full provision and its conditions or exceptions.'
            return with_reference_note(question,sources,text)
    lines=[]; seen=set()
    terms=set(words(question))
    for i,source in enumerate(sources,1):
        body=source.get('content','')
        # Remove standalone page headers and stray PDF glyphs only in the
        # rendered snippet; the full evidence and source locators stay intact.
        body=clean_pdf(body)
        body='\n'.join(line for line in body.splitlines() if not FOOTNOTE.match(line)
                       and not re.match(r'^APPENDIX\s+[IVX]+\b',line,re.I))
        parts=sentences(complete_text(body))
        if not parts:continue
        ranked=sorted(enumerate(parts),key=lambda x:(-len(terms & set(words(x[1]))),x[0]))
        snippet=trim(ranked[0][1],340)
        if not snippet or snippet.casefold() in seen:continue
        seen.add(snippet.casefold())
        label=source.get('filename','Legal source')
        locator=public_locator(source.get('source_reference'))
        if locator:label+=' — '+locator
        lines.append(f"- **{safe_md(label)}:** {safe_md(snippet)} [S{i}]")
        if len(lines)>=3:break
    if not lines:return with_reference_note(question,sources,'A matching legal source was found. Open Sources for the full provision.')
    note=repeal_notice(question,sources)
    return with_reference_note(question,sources,'### Key source points\n\n'+'\n'.join(lines)+
            ('\n\n**Legal status:** '+note if note else '')+
            '\n\nOpen Sources for the full wording, exceptions and context. These are source excerpts, not a complete interpretation.')
