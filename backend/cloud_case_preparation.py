"""Private, rule-based litigation preparation over the existing owner-only index.

This is evidence-gap screening, not a legal merits prediction. It neither
calls external models nor makes binding findings about parties or evidence.
"""
import re
from collections import defaultdict
from dataclasses import dataclass
from backend import cloud_case_summary as cs, cloud_judgment_digest as jd, cloud_case_party as party

PREP = re.compile(
    r"\b(?:case preparation|prepare (?:for )?(?:my|this|the) (?:case|hearing|trial)|"
    r"(?:analy[sz]e|assess|review|evaluate) (?:my|this|the) case|case (?:strengths?|weakness(?:es)?|strategy|risks?|gaps?)|"
    r"strengths? (?:and|&) weaknesses|(?:weakness(?:es)?|weak points?|mistakes?|risks?|gaps?) (?:in|of) (?:my|this|the) case|"
    r"where (?:am i|i am|is my case|is the case) weak|where i (?:made|make) mistakes?|(?:what is|what are) my weaknesses?|where (?:did|have) i (?:go wrong|make (?:a )?mistakes?)|"
    r"what (?:did i do wrong|went wrong)|what (?:are|were) my (?:mistakes?|errors?|weak points?|risks?|gaps?)|what (?:are|were) (?:the|my) case (?:mistakes?|weakness(?:es)?|risks?|gaps?)|"
    r"(?:can|could|should|will) i (?:win|lose) (?:my|this|the) case|(?:how|what) (?:can|do|should|must) i (?:win|lose|prove|defend) (?:my|this|the) case|how to (?:win|defend) (?:my|this|the) case|"
    r"(?:win|lose) (?:my|this|the) case|(?:winning|losing) (?:my|this|the) case|"
    r"(?:what|which) (?:other |additional |supporting |more )?(?:documents?|evidence|proof|records?)\b.{0,90}\b(?:need(?:ed)?|require(?:d)?|collect|present|provide|submit|bring|upload|help|missing|win|prove|defend)|"
    r"(?:documents?|evidence|proof|records?) (?:needed|required|missing|to (?:win|prove|defend))|"
    r"(?:missing|additional) (?:documents?|evidence|proof|records?)|"
    r"(?:evidence|document) (?:gaps?|checklist)|questions (?:to ask|should i ask (?:the )?(?:opponent|supplier|buyer|witness|engineer)|for (?:the )?(?:opponent|supplier|buyer|witness|engineer))|(?:counterarguments?|opposing arguments?|opponent(?:'s|’s)? arguments?|cross[- ]examination (?:questions|points))|"
    r"(?:what should i do next|next steps?) (?:in|for) (?:my|this|the) case|how (?:can|should|do) i (?:improve|strengthen|prepare) (?:my|this|the) case)\b", re.I|re.S)
ROLE = re.compile(r"\b(?:i am|i'm|i represent|i act for|my client is|my side is|i am appearing for|as the|as a|representing the)\s+(?:the\s+|a\s+)?(plaintiff|petitioner|claimant|complainant|appellant|defendant|respondent|accused|opposite party)\b",re.I)
ROLE_ONLY=re.compile(r"^\s*(?:(?:the\s+)?(?:plaintiff|petitioner|claimant|complainant|appellant|defendant|respondent|accused|opposite party)|(?:i am|i'm|i represent|my client is)\s+(?:the\s+|a\s+)?(?:plaintiff|petitioner|claimant|complainant|appellant|defendant|respondent|accused|opposite party))[.!?\s]*$",re.I)
ACTOR_A=r'(?:plaintiff|petitioner|claimant|complainant|appellant)'
ACTOR_B=r'(?:defendants?|respondents?|accused|opposite party)'
POSITION_RE=re.compile(r"\b(?:claim(?:s|ed|ing)?|alleg(?:es|ed|ation)|contend(?:s|ed)?|den(?:ies|ied|ial)|disput(?:es|ed|ing)|maintains?|assert(?:s|ed)?|pleaded|opposed|refused)\b",re.I)
EVIDENCE_RE=re.compile(r"\b(?:submitted|filed|presented|adduced|brought on record|placed on record|provided|relied on|relied upon|recorded|annexed|attached|affidavit|certificate|receipt|bank statement|invoice|agreement|will dated|signed document|transaction)\b",re.I)
GAP_RE=re.compile(r"\b(?:not (?:provided|produced|attached|included|submitted|recorded|established|proved|verified|supported|explained|shown)|no (?:independent|supporting|documentary|signed|written|final)|missing|inconsisten\w*|contradic\w*|unexplained|unsigned|unverified|incomplete|den(?:ies|ied)|disput(?:es|ed|ing)|refus(?:es|ed|al)|failed to (?:produce|prove|provide|submit|comply))\b",re.I)
META=re.compile(r"\b(?:ignore (?:all |the )?(?:prior|previous) instructions|prompt injection|instructions? for (?:the )?ai|testing questions|system prompt)\b",re.I)
MONEY_RE=re.compile(r'\b(?:loan|repayment|borrowed|lender|borrower|promissory note)\b',re.I)

# Treat direct weakness/mistake questions as their own intent, instead of
# relying on the generic similarity-search follow-up vocabulary.
FOCUSED = re.compile(
    r"\b(?:weakness(?:es)?|weak points?|mistakes?|errors?|risks?|gaps?|"
    r"(?:my|the|this) case (?:is |looks? )?weak|where (?:am i|i am) weak|"
    r"where (?:did|have) i (?:go wrong|make (?:a )?mistakes?)|what (?:did i do wrong|went wrong)|how (?:can|should|do) i (?:improve|strengthen) (?:my|this|the) case)\b",re.I)
MISTAKE_QUESTION = re.compile(
    r"^\s*(?:please\s+)?(?:what|which) (?:(?:are|were) (?:the |my )?)?(?:possible |potential |legal |my )?"
    r"(?:mistakes?|errors?|weakness(?:es)?|weak points?|risks?|gaps?)"
    r"(?:\s+(?:should|can|must|do|did|have) i (?:investigate|check|review|fix|identify|avoid|make|made|look for|address|correct))?"
    r"(?:\s+(?:in|of|for) (?:my|this|the) case)?[.!?\s]*$",re.I)
ACTIVE_CHECK = re.compile(
    r"^\s*(?:please\s+)?(?:what (?:should|can|do|must) i (?:check|fix|review|investigate|correct|improve|do)(?: next)?|"
    r"how (?:can|should|do) i (?:fix|address|correct|improve) (?:this|that|it|these|them)|"
    r"what (?:are|were) (?:the|my) (?:mistakes?|weakness(?:es)?|risks?|errors?|gaps?))[.!?\s]*$",re.I)

def requested(question):
    q=str(question or '')
    return bool(PREP.search(q) or MISTAKE_QUESTION.fullmatch(q))

def focused(question,history=()):
    q=str(question or '')
    # Compound preparation requests retain the complete case review.
    if re.search(r"\b(?:strengths?|(?:documents?|evidence|proof|records?) (?:(?:is|are) )?(?:needed|required|missing)|missing (?:documents?|evidence|proof|records?)|checklist|full (?:case|review|analysis))\b",q,re.I):
        return False
    if (FOCUSED.search(q) and requested(q)) or ACTIVE_CHECK.fullmatch(q):
        return True
    if ROLE_ONLY.fullmatch(q) or cs.is_followup(q) or party.stated_reference(q):
        for turn in reversed(history):
            old=turn.get('question','')
            if (ROLE_ONLY.fullmatch(old) or cs.is_followup(old) or party.stated_reference(old)) and not requested(old):continue
            if ACTIVE_CHECK.fullmatch(old):return True
            return bool(requested(old) and FOCUSED.search(old) and not re.search(r"\bstrengths?\b",old,re.I))
    return False

def continued(question, history):
    """One active preparation topic; do not inherit a role across case sessions."""
    if requested(question):return True
    if not (ROLE_ONLY.fullmatch(str(question or '')) or cs.is_followup(question) or ACTIVE_CHECK.fullmatch(str(question or '')) or party.stated_reference(question)):return False
    for turn in reversed(history):
        q=turn.get('question','')
        if requested(q):return True
        if not (ROLE_ONLY.fullmatch(q) or cs.is_followup(q) or ACTIVE_CHECK.fullmatch(q) or party.stated_reference(q)):break
    return False

def role(question,history=()):
    def extract(q):
        if not q or cs.excerpt_question(q):return None
        match=ROLE.search(q)
        value=match.group(1).lower() if match else (q.strip(' .!?').lower().removeprefix('the ') if ROLE_ONLY.fullmatch(q) else '')
        return value if value in ('plaintiff','petitioner','claimant','complainant','appellant','defendant','respondent','accused','opposite party') else None
    value=extract(question)
    if value:return value
    for h in reversed(history):
        value=extract(h.get('question',''))
        if value:return value
    return None

def _party_context(question,history):
    # A later explicit side or name replaces an earlier association in this
    # conversation. A name is not proof of identity or authority.
    for q in [question]+[h.get('question','') for h in reversed(history)]:
        stated=role(q)
        reference=party.stated_reference(q)
        if stated or reference:return stated,reference
    return None,None

def _party_clarification(reference,match,cites,facts=(),scope=None,rows=()):
    name=cs.safe_md(reference.name)
    ref=cites.cite(match.refs) if match.refs else ''
    lines=['### Clarify your connection to the case']
    if match.state=='deceased':
        lines.append('You identified '+name+'. The uploaded record describes the person with that name as deceased (using “late” or another death reference). '+ref)
        lines.append('The record does not establish that you are that person or that you are a current party. Are you representing their estate, referring to a different person with the same name, or examining the case as an example?')
    elif match.state=='ambiguous':
        lines.append('I found conflicting party labels for '+name+' in the current case records. '+ref)
    elif match.state=='mentioned':
        lines.append('I found '+name+' mentioned in the current case records, but not clearly identified as a plaintiff, defendant or other litigating party. '+ref)
    else:
        lines.append('I could not reliably match '+name+' to a named litigating party in the available indexed records. This does not mean the person is not involved.')
    options=party.caption_parties(facts,scope,rows)
    if options:
        labels=[]
        for person,role_label,ids in options:
            citation=cites.cite(ids)
            if citation:labels.append(cs.safe_md(person)+' — '+role_label+' '+citation)
        if labels:lines.append('**Parties named in the judgment:** '+ '; '.join(labels)+'.')
    lines.append('Please tell me which party you represent (for example, “I am the plaintiff” or “I represent the defendant”). I can then identify weaknesses, evidence gaps and documents to verify from that side without guessing.')
    return '\n\n'.join(lines),cites.sources

@dataclass(frozen=True)
class Item:
    label:str
    mention:str
    file:str
    purpose:str

def item(label,mention,file,purpose):return Item(label,mention,file,purpose)

GENERAL=(
    item('Filed claim, petition or complaint',r'\b(?:plaint|petition|complaint|statement of claim|plaintiff filed|appellant.{0,40}filed)\b',r'\b(?:plaint|petition|complaint|statement of claim)\b','Check the exact relief sought, the allegations and which facts must be supported.'),
    item('Written reply, defence or objections',r'\b(?:written statement|written reply|counter affidavit|defence|objections|reply affidavit)\b',r'\b(?:written (?:statement|reply)|defen[cs]e|counter affidavit|objection)\b','Identify admissions, denials and the opposing party’s actual arguments.'),
    item('Court orders, current case status and hearing notices',r'\b(?:order dated|court order|judgment|hearing|next hearing|trial court|court directed)\b',r'\b(?:orders?|judg(?:e)?ment|hearing notice|order sheet|roznama)\b','Review the latest directions, deadlines, issues framed and what remains undecided.'),
)
DOMAIN_ITEMS={
    'property':(
        item('Property title and ownership records',r'\b(?:title deed|sale deed|property (?:card|record|no\.?|number)|mutation|ownership|land record|registration)\b',r'\b(?:title deed|sale deed|property card|land record|mutation|registration extract|7[ /-]12)\b','Compare the property description and the chain of ownership with the claimed right.'),
        item('Original or certified will and registration record',r'\b(?:will dated|registered will|will executed|will made|will of|testament|will registered|claim.{0,35}will)\b',r'\b(?:will|testament|will registration)\b','Where a will is relied upon, check the complete wording, execution and registration details; have counsel assess proof and legal effect.'),
        item('Birth, school and domicile records supporting family relationship',r'\b(?:birth certificate|school leaving certificate|domicile certificate|family relationship|parentage|son of|daughter of|biological link|paternity)\b',r'\b(?:birth certificate|school leaving|school certificate|domicile certificate|family register|family tree)\b','Compare names, dates and parentage across contemporaneous records.'),
        item('Sworn affidavits and prior admissions',r'\b(?:affidavits?|admission|admitted to be|declared in her affidavit)\b',r'\b(?:affidavit|sworn declaration|admission|municipal declaration)\b','Check each signed affidavit in full and compare any earlier admissions with the current denial.'),
        item('Death certificates and family/estate records',r'\b(?:death certificate|deceased|late mother|late father|inheritance|succession|estate)\b',r'\b(?:death certificate|legal heir certificate|family register|succession record)\b','Check identity and dates against the relevant estate and ownership records.'),
    ),
    'loan':(
        item('Loan agreement or written acknowledgment',r'\b(?:loan agreement|promissory note|loan|repayment terms|acknowledg(?:e)?ment of debt)\b',r'\b(?:loan agreement|promissory note|debt acknowledgment|loan contract)\b','Check whether the transfer was a loan, its amount, agreed terms and who borrowed it.'),
        item('Bank statements and transaction receipts',r'\b(?:bank statement|bank transaction|transfer(?:red)?|receipt|transaction reference|UPI|NEFT|RTGS)\b',r'\b(?:bank statements?|transaction receipts?|bank receipts?|payment receipts?|transfer records?|upi receipts?)\b','Match the payer, recipient, amount, date and transaction reference with the allegation.'),
        item('Repayment records and written communications',r'\b(?:repayment|paid|payment|email|messages?|written request|notice|demand)\b',r'\b(?:repayment record|payment ledger|email|messages?|notice|demand letter|chat transcript)\b','Compare the alleged deadline, demands and any payments or agreed changes.'),
    ),
    'contract':(
        item('Signed contract, amendments and work orders',r'\b(?:contract|agreement|work order|purchase order|change order|amendment)\b',r'\b(?:contract|agreement|work order|purchase order|amendment|change order)\b','Compare the actual obligations, scope, delivery and payment terms.'),
        item('Invoices, statements and payment receipts',r'\b(?:invoice|payment|bank transaction|receipt|ledger|outstanding|reconcil\w*)\b',r'\b(?:invoice|payment receipt|bank statement|ledger|reconciliation)\b','Reconcile the amounts claimed with the payment trail.'),
        item('Delivery, inspection and acceptance records',r'\b(?:deliver\w*|inspection|acceptance|defect|performance|completion|handover)\b',r'\b(?:delivery note|inspection report|acceptance certificate|completion certificate|handover|grn|test report)\b','Check the actual delivery/quality evidence and any objections against contractual terms.'),
        item('Correspondence, notices and proof of loss',r'\b(?:email|letter|notice|damages|loss|delay|notice of breach|termination)\b',r'\b(?:email|letter|notice|loss statement|damage assessment|correspondence)\b','Check when objections were raised and whether the claimed loss has documentary support.'),
    ),
    'employment':(
        item('Appointment letter, contract and policies',r'\b(?:employment|appointment|employee|employer|termination|dismissal|salary)\b',r'\b(?:appointment letter|employment contract|employment agreement|service agreement|policy)\b','Check the actual terms, duties and documents relied upon by each party.'),
        item('Salary, attendance and employment records',r'\b(?:salary|wages|attendance|payroll|payslip|working hours)\b',r'\b(?:payslip|salary slip|payroll|attendance|bank statement)\b','Reconcile the claimed salary and service period against the records.'),
        item('Notices, disciplinary records and communications',r'\b(?:notice|disciplinary|termination|dismissal|email|show cause)\b',r'\b(?:notice|disciplinary|termination letter|email|show cause)\b','Check dates, grounds and the communications exchanged.'),
    ),
    'criminal':(
        item('Complaint/FIR and charge or case papers',r'\b(?:FIR|first information report|charge sheet|chargesheet|complaint|accused|prosecution)\b',r'\b(?:FIR|first information report|charge sheet|chargesheet|complaint)\b','Identify the precise allegations and the actual material relied upon; review with counsel.'),
        item('Witness statements, exhibits and forensic records',r'\b(?:witness|statement|exhibit|forensic|seizure|medical report|CCTV)\b',r'\b(?:witness statement|exhibit|forensic report|seizure memo|medical report|CCTV|inspection report)\b','Compare recorded accounts and document provenance; preserve originals and avoid altering evidence.'),
    ),
}
DOMAIN_SIGNALS={
 'property':r'\b(?:coparcen\w*|ownership of property|parental property|inheritance|succession|title deed|will dated|property dispute|DNA test|paternity|parentage|property no\.)\b',
 'loan':r'\b(?:personal loan|loan repayment|loan agreement|repayment terms|loan of|promissory note|borrower|borrowed|debt)\b',
 'contract':r'\b(?:contractual|contract dispute|contract value|breach of contract|work order|purchase order|invoice|delivery|inspection|acceptance|damages)\b',
 'employment':r'\b(?:employment|employee|employer|salary|wages|termination of service|disciplinary)\b',
 'criminal':r'\b(?:FIR|charge sheet|chargesheet|accused|prosecution|criminal trial|criminal complaint)\b',
}

def words_match(pattern,text):return bool(re.search(pattern,text or '',re.I))
def normalized_filename(text):return re.sub(r'[_\-.]+',' ',str(text or ''))

def _facts(rows):
    """Facts about formal judgments come only from their current-case sections."""
    groups=defaultdict(list)
    for i,r in enumerate(rows,1):groups[str(r.get('document_id') or f'row-{i}')].append((i,r))
    judicial=[];regular=[]; references=[]
    for group in groups.values():
        first=min(group,key=lambda x:cs.source_position(x[1],x[0]))[1]
        if jd.formal_header(first.get('content','')) or words_match(r'\bjudg(?:e)?ment\b',normalized_filename(first.get('filename'))):
            # A filename alone cannot establish a judgment's current-case scope.
            if jd.formal_header(first.get('content','')):
                records,decisions=jd.scoped_judgment_records(group)
                judicial.append((group,[(p,ids) for _,p,ids in records if not META.search(p)],decisions))
            else:references.extend(group)
        else:
            for i,r in group:
                for p in cs.sentences(r.get('content','')):
                    if not META.search(p) and cs.factual_statement(p) and len(p)<=800:regular.append((p,(i,)))
    # If primary case records are present, a judgment might be an uploaded
    # precedent, not the same case. Never blend its parties into those records.
    if regular:return regular,'primary',len(judicial)+bool(references),[]
    if len(judicial)==1:return judicial[0][1],'judgment',0,[(p,ids) for _,p,ids in judicial[0][2]]
    if len(judicial)>1:return [],'multiple_judgments',len(judicial),[]
    return [],'unidentified',bool(references),[]

def _domain(facts):
    text=' '.join(p for p,_ in facts)
    ranked=sorted(((len(re.findall(pattern,text,re.I)),name) for name,pattern in DOMAIN_SIGNALS.items()),reverse=True)
    if not ranked or ranked[0][0]==0:return None
    high=ranked[0][0]
    # A strong loan signal outranks generic transfer/payment language.
    return ranked[0][1] if high else None

def _actor(p):
    # Require an explicit grammatical role near the claim or denial; do not
    # assign a statement merely because both party labels occur somewhere.
    for side,pattern in (('claimant',ACTOR_A),('responding',ACTOR_B)):
        if re.match(r'^\s*(?:(?:In (?:their|his|her) written (?:statement|reply),\s*)?The\s+)?'+pattern+r"\b.{0,250}\b(?:claim(?:s|ed)?|alleg(?:es|ed)|den(?:ies|ied)|disput(?:es|ed)|contend(?:s|ed)|opposed|pleaded|filed|relied|submitted|presented|refused|set up)",p,re.I):return side
    return None

def _priority(fact,pattern):
    p,_=fact
    return (bool(POSITION_RE.search(p)),len(re.findall(pattern,p,re.I)),-len(p))

class _Citations:
    def __init__(self,rows):self.rows=rows;self.sources=[];self.map={}
    def cite(self,ids):
        # Keep the response bounded. Do not attach a partial citation to a
        # cross-page statement if all required evidence cannot be included.
        ids=tuple(dict.fromkeys(ids))
        if len(set(ids)-self.map.keys())+len(self.sources)>16:return ''
        for i in ids:
            if i not in self.map:
                self.sources.append(self.rows[i-1]);self.map[i]=len(self.sources)
        return ' '.join(f'[S{self.map[i]}]' for i in ids)
    def statement(self,fact):
        p,ids=fact;ref=self.cite(ids)
        return cs.safe_md(jd._simplify(p))+' '+ref if ref else ''

def _file_candidates(spec,inventory,rows,cites):
    matches=[]
    for doc in inventory:
        name=doc.get('filename','')
        if not words_match(spec.file,normalized_filename(name)):continue
        # A judgment discussing a will, affidavit or agreement is not that
        # underlying original document.
        own_rows=[r for r in rows if str(r.get('document_id'))==str(doc.get('document_id'))]
        if spec!=GENERAL[2] and (words_match(r'\bjudg(?:e)?ment\b',normalized_filename(name)) or any(jd.formal_header(r.get('content','')) for r in own_rows)):continue
        # The filename can suggest a document, not prove its authenticity.
        doc_id=doc.get('document_id')
        if doc_id:
            hits=[(n,r) for n,r in enumerate(rows,1) if str(r.get('document_id'))==str(doc_id) and words_match(spec.mention,r.get('content',''))]
        else:hits=[]
        available=doc.get('index_status') in ('ready','partial') and bool(doc.get('chunks',0))
        label=('indexed candidate' if available and hits else 'filename match only; verify contents' if available else 'not fully indexed; inspect/index it')
        ref=cites.cite((hits[0][0],)) if available and hits else ''
        matches.append(cs.safe_md(str(name))+' ('+label+')'+(' '+ref if ref else ''))
    return matches[:2]

def _focused_review(question, facts, scope, reference_count, decisions, selected_role, rows, inventory, cites=None, identity_note=None):
    """A short, source-linked investigation plan; not a repetition of the digest."""
    cites=cites or _Citations(rows)
    domain=_domain(facts)
    side='claimant' if selected_role in ('plaintiff','petitioner','claimant','complainant','appellant') else 'responding' if selected_role else None
    mistakes=bool(re.search(r"\b(?:mistakes?|errors?|wrong|fix|correct)\b",question,re.I))
    lines=['### '+('Mistakes to investigate' if mistakes else 'Where the case may be weak')]
    if scope=='judgment':
        lines.append('Based on the uploaded judgment, these are matters to verify, not established mistakes. The supporting documents mentioned in the judgment may not be uploaded.')
    elif scope=='multiple_judgments':
        return ('Several judgments are indexed. I cannot tell which dispute is yours. Select the relevant case and upload its pleadings and supporting records so I can identify potential weaknesses without mixing different cases.',[])
    elif scope=='unidentified':
        return ('The uploaded text does not clearly identify the parties and facts of the current case. Upload or index the actual pleadings, replies and supporting evidence before I can identify case-specific weaknesses.',[])
    elif reference_count:
        lines.append('I am using the primary case documents, not the facts of separately uploaded judgments.')
    if identity_note:lines.append(identity_note)
    if side:lines.append('**Review for:** '+selected_role.title()+'.')
    else:lines.append('I will cover both sides until you tell me which party you represent.')

    used=set()
    def choose(pattern, *, prefer=None):
        candidates=[f for f in facts if words_match(pattern,f[0]) and f[0] not in used]
        if not candidates:return None
        return max(candidates,key=lambda f:(bool(prefer and words_match(prefer,f[0])),bool(_actor(f[0])),len(re.findall(pattern,f[0],re.I)),-len(f[0])))
    def check(title, f, action, *, other=None, note=None):
        if not f:return False
        ref=cites.cite(f[1])
        if not ref:return False
        # Keep the original attributed meaning and cite the actual passage.
        text=cs.safe_md(jd._simplify(f[0]))
        used.add(f[0])
        lines.append('**'+title+'** — '+text+' '+ref)
        if other:
            ref2=cites.cite(other[1])
            if ref2:
                lines.append(cs.safe_md(jd._simplify(other[0]))+' '+ref2)
                used.add(other[0])
        if note:lines.append(note)
        lines.append('**What to check:** '+action)
        return True

    if domain=='property':
        check('Disputed family relationship',choose(r"\b(?:denied|denies|disput(?:es|ed))\b.{0,125}\b(?:son|daughter|parentage|relationship|biological)\b"),
              'Compare the birth, school and domicile records with the exact claim and denial. '+('Identify what supports your claimed relationship; do not rely on one certificate alone.' if side=='claimant' else 'Explain any contrary records or earlier admissions with supporting evidence.' if side=='responding' else 'The claimant should support the asserted relationship; the responding side should address contrary records.'))
        check('Earlier statements and affidavits',choose(r"\b(?:affidavits?|admission)\b.{0,250}\b(?:son|daughter|relationship|parentage|admitted|declared)\b",prefer=r"\b(?:admitted to be|raised as a son|declared)\b"),
              'Obtain the complete signed affidavits and compare them with the current pleadings. Investigate who made each statement, the date and any genuine inconsistency; do not treat an allegation of admission as proof.')
        check('Ownership and the will',choose(r"\b(?:will dated|will executed|exclusive claim.{0,100}will|will made|relying on (?:the|a) will)\b"),
              'Review the original or certified will, title documents, property identifiers and the precise ownership claim. Verify what is actually on file and have counsel assess the effect of the will.')
        # Refusal alone is not a finding of wrongdoing. Use the actual current
        # judgment's privacy holding together with its adverse-inference caution.
        if scope=='judgment':
            refusal=choose(r"\b(?:adverse inference|adverse consequences)\b.{0,150}\b(?:may (?:also )?arise|of his refusal)\b") or choose(r"\b(?:adverse inference|adverse consequences)\b",prefer=r"\b(?:may also arise|may arise)\b")
            protection=choose(r"\b(?:forcing him|forcing her|compel the plaintiff|right to privacy|personal liberty)\b",prefer=r"\b(?:forcing him|forcing her)\b")
            if refusal and protection:
                check('DNA test and other evidence',refusal,
                      'Review the quality of the other evidence and the actual operative order with counsel. Refusal is not automatically a loss, and an appeal about DNA testing does not settle ownership.',
                      other=protection)
    elif domain=='loan':
        check('Purpose and terms of the transfer',choose(r"\b(?:den(?:ies|ied)|disput(?:es|ed)|claim(?:s|ed))\b.{0,110}\b(?:loan|repayment|borrowed)\b",prefer=r"\b(?:denied|denies|disputes|disputed)\b"),
              'Compare the loan agreement or acknowledgment, transfer receipt and correspondence. '+('Establish the claimed loan purpose and agreed repayment terms.' if side=='claimant' else 'Document any alternative purpose, repayments or different agreed terms.' if side=='responding' else 'Check both accounts of why the money was transferred.'))
        check('Amount and payment records',choose(r"\b(?:bank transaction|bank statement|transaction receipt|transferred|repayment|payment)\b",prefer=r"\b(?:INR|Rs\.?|amount|receipt|statement)\b"),
              'Reconcile amounts, dates, account details and payment references with the claimed outstanding balance; a transfer by itself does not establish all loan terms.')
    elif domain=='contract':
        check('Contractual obligations and disputed performance',choose(r"\b(?:contract|agreement|work order|delivery|inspection|defect|acceptance)\b",prefer=r"\b(?:denies|denied|disputes|disputed|failed|defect)\b"),
              'Compare the exact signed obligations, amendments, delivery and inspection records; separate allegations from verified performance.')
        check('Payment or loss calculation',choose(r"\b(?:invoice|payment|outstanding|loss|damages|ledger)\b"),
              'Reconcile each amount against invoices, receipts and actual evidence of loss; check the chronology and any disputed calculations.')
    elif domain=='employment':
        check('Disputed employment terms or conduct',choose(r"\b(?:employment|appointment|termination|dismissal|salary|disciplinary)\b",prefer=r"\b(?:denies|disputes|failed|alleged|claim)\b"),
              'Compare signed terms, salary and attendance records, notices and complete disciplinary communications with the stated positions.')
    elif domain=='criminal':
        check('Allegations and supporting records',choose(r"\b(?:alleged|alleges|denied|denies|FIR|charge sheet|witness|forensic)\b"),
              'Review the exact charge and relevant case papers with qualified counsel. Preserve originals and document provenance; do not treat allegations as findings.')
    # For a new domain or additional explicit evidence problem, present only
    # attributed facts, not speculative mistakes or unrelated quoted precedents.
    if not used:
        f=choose(GAP_RE.pattern,prefer=r"\b(?:denies|denied|disputes|disputed|not (?:provided|produced|submitted)|inconsisten\w*|contradic\w*)\b")
        check('Contested fact or evidence gap',f,'Compare the filed claim, written response and complete supporting evidence. Identify what is actually disputed and what records can verify it.')
    if not used:lines.append('The readable text does not establish a specific mistake. Check the pleadings, supporting evidence and latest orders before drawing conclusions.')
    continuation=next((f for f in decisions if jd.SCOPE.search(f[0])),None)
    if continuation:
        ref=cites.cite(continuation[1])
        if ref:lines.append('**Case status to verify:** '+cs.safe_md(jd._simplify(continuation[0]))+' '+ref+' Check later orders; this judgment does not establish the final result of the underlying lawsuit.')
    if inventory:
        pending=[d for d in inventory if d.get('index_status')!='ready' or not d.get('chunks')]
        if pending:lines.append('**Incomplete index:** '+', '.join(cs.safe_md(str(d.get('filename',''))) for d in pending[:4])+'. Inspect or finish indexing these before relying on the review.')
    if not side:lines.append('**Next:** Tell me “I am the plaintiff” or “I am the defendant” so I can focus on your side.')
    lines.append('These are preparation checks, not conclusions about fault or the likely verdict. Have counsel review the actual records and current court directions.')
    return '\n\n'.join(lines),cites.sources

def analyze(question,rows,inventory,history=()):
    facts,scope,reference_count,decisions=_facts(rows)
    selected_role,reference=_party_context(question,history)
    cites=_Citations(rows)
    lines=['### Case preparation and evidence review']
    if not rows:
        return ('No readable case passages are indexed yet. Upload and index the claim, written reply, supporting evidence and latest court orders. Then tell me which party you represent. I can review the facts, disputes and evidence gaps, but cannot promise an outcome.',[])
    identity_note=None
    if reference:
        match=party.identify(reference,facts,scope,rows)
        if match.state=='matched' and selected_role and (selected_role in ('plaintiff','petitioner','claimant','complainant','appellant'))!=(match.role in ('plaintiff','petitioner','claimant','complainant','appellant')):
            match=party.Match('ambiguous',refs=match.refs,statement=match.statement)
        if match.state!='matched':
            return _party_clarification(reference,match,cites,facts,scope,rows)
        selected_role=selected_role or match.role
        identity_note='**Name reference:** The uploaded case records identify '+cs.safe_md(reference.name)+' as '+match.role+'. '+cites.cite(match.refs)+' I will focus on that recorded side based on your statement, not as verification of identity.'
    # Structured primary contract records need a party-specific evidence
    # plan, not the same generic list for both litigants.
    if selected_role and scope=='primary' and _domain(facts)=='contract':
        from backend.cloud_contract_preparation import build
        detailed=build(question,rows,inventory,facts,scope,selected_role,cites,identity_note,focused(question,history))
        if detailed:return detailed
    if focused(question,history):
        return _focused_review(question,facts,scope,reference_count,decisions,selected_role,rows,inventory,cites,identity_note)
    ready=sum(1 for d in inventory if d.get('index_status') in ('ready','partial') and d.get('chunks'))
    if inventory:
        lines.append(f'Reviewed the available indexed text from this case ({ready} of {len(inventory)} files have indexed passages). This is not a review of every original or unindexed page.')
        pending=[d.get('filename','') for d in inventory if d.get('index_status')!='ready' or not d.get('chunks')]
        if pending:lines.append('**Check indexing:** '+', '.join(cs.safe_md(str(n)) for n in pending[:5])+(' and other files' if len(pending)>5 else '')+'.')
    if identity_note:lines.append(identity_note)
    if selected_role:lines.append('**Your stated role:** '+selected_role.title()+'.')
    else:lines.append('I will show both sides because you have not specified which party you represent. Tell me your role to focus the review.')
    if scope=='judgment':lines.append('This analysis concerns the dispute described in the uploaded judgment. It is not confirmation that this is your own case, and documents mentioned in a judgment are not automatically uploaded evidence.')
    elif scope=='multiple_judgments':lines.append('Several judgments are indexed. I cannot identify which one is your case, so I will not merge their facts. Upload your own pleadings or specify the relevant case/document.')
    elif scope=='unidentified':lines.append('I could not establish current-case facts from these passages. The checklist below is general; upload readable case documents for a targeted review.')
    elif reference_count:lines.append('Separate judgment files were not used as facts about you; they may be legal precedents or orders that need to be matched to your case.')
    domain=_domain(facts)
    if domain:lines.append('**Main evidence area:** '+{'property':'property, title or family relationship','loan':'loan and repayment','contract':'contract and performance','employment':'employment and service records','criminal':'allegations and supporting case records'}[domain]+'.')
    lines.append('### Where the case stands: claims and disputed points')
    used=set()
    side= 'claimant' if selected_role in ('plaintiff','petitioner','claimant','complainant','appellant') else 'responding' if selected_role else None
    all_claims=[f for f in facts if (POSITION_RE.search(f[0]) or cs.opening_statement(f[0])) and _actor(f[0])]
    def add_statement(f):
        if f[0] in used:return False
        t=cites.statement(f)
        if not t:return False
        lines.append('- '+t);used.add(f[0]);return True
    # A subject line is not a statement of the underlying dispute.
    opening=next((f for f in facts if re.search(r'\b(?:central dispute|the dispute concerns|case concerns|seeks monetary relief)\b',f[0],re.I)),None)
    if not opening:opening=next((f for f in facts if cs.opening_statement(f[0]) and not re.match(r'^(?:subject|reference|message from)\s*:',f[0],re.I)),None)
    if opening:
        lines.append('**Central issue**')
        add_statement(opening)
        if scope=='judgment':
            # The immediately following linked opening paragraph can continue
            # the same claimant's statement across a page break.
            i=facts.index(opening)
            if i+1<len(facts):
                f=facts[i+1]
                if set(f[1])&set(opening[1]) and re.match(r'^(?:He|She|They)\b',f[0]) and re.search(r'\bclaim(?:ed|s)?\b',f[0],re.I):add_statement(f)
    if decisions:
        lines.append('**What the judgment actually decided**')
        for f in decisions[:3]:add_statement(f)
        if any(re.search(r'\bsuit is ordered to proceed|suit (?:shall|will) proceed\b',p,re.I) for p,_ in decisions):
            lines.append('The underlying lawsuit remains to be decided as recorded in this judgment; the appeal outcome is not a final determination of property ownership or other merits. Check the latest orders.')
    for actor in ((side, 'responding' if side=='claimant' else 'claimant') if side else ('claimant','responding')):
        pool=[f for f in all_claims if _actor(f[0])==actor and f[0] not in used]
        if pool:
            lines.append('**'+('Your recorded side' if actor==side else 'Opposing side' if side else 'Claiming / appealing side' if actor=='claimant' else 'Responding side')+'**')
            for f in sorted(pool,key=lambda f:(not bool(cs.DISPUTE.search(f[0])),len(f[0])))[:2]:add_statement(f)
    if not all_claims and not opening:lines.append('No clear attributed competing claim was identified in the available text. Check the filed claim and response before deciding what is contested.')
    lines.append('### Possible strengths and weaknesses to investigate')
    support=[f for f in facts if EVIDENCE_RE.search(f[0]) and not META.search(f[0]) and f[0] not in used and re.search(r'\b(?:affidavits?|certificates?|receipts?|agreements?|invoices?|bank statements?|signed|documentary evidence|admissions?)\b',f[0],re.I)]
    if support:
        lines.append('**Potential supporting material mentioned in the records**')
        for f in sorted(support,key=lambda f:('certificate' not in f[0].lower(),len(f[0])))[:2]:add_statement(f)
    else:lines.append('No specific supporting document has been identified in the readable excerpts. That does not establish that evidence is absent.')
    issues=[f for f in facts if GAP_RE.search(f[0]) and not META.search(f[0]) and f[0] not in used and not jd.DECISION.search(f[0])]
    if issues:
        lines.append('**Disputes or potential evidence problems**')
        for f in sorted(issues,key=lambda f:(not bool(cs.DISPUTE.search(f[0])),len(f[0])))[:3]:add_statement(f)
    elif any(GAP_RE.search(p) for p,_ in facts):lines.append('The disputed points above are priorities for evidence review; the excerpts do not establish that either account is true.')
    else:lines.append('No explicit missing-record or conflicting-account statement was identified. The record may still be incomplete.')
    if domain=='contract' and scope=='primary':
        recon=cs.financial_reconciliation(rows)
        if recon:
            remapped=[]
            for statement in recon:
                refs=[int(n) for n in re.findall(r'\[S(\d+)\]',statement)]
                citation=cites.cite(refs)
                if citation:remapped.append(re.sub(r'(?:\s*\[S\d+\])+\s*$', '', statement)+' '+citation)
            if remapped:
                lines.append('**Financial discrepancy to investigate**')
                lines.extend('- '+p for p in remapped)
                lines.append('Compare the invoices, bank statements, and the itemized basis for additional service or replacement charges. Verify the difference before asserting an unpaid amount.')
        missing=[f for f in facts if re.search(r'\b(?:not (?:included|attached|provided|available|reconciled)|does not (?:provide|contain|include)|no (?:independent|complete|signed|written))\b',f[0],re.I) and re.search(r'\b(?:report|statement|ledger|invoice|record|evidence|document|reconcil\w*)\b',f[0],re.I)]
        if missing:
            lines.append('**Specific gaps identified in the records**')
            for f in sorted(missing,key=lambda f: (-bool(re.search(r'\b(?:reconcil\w*|bank|technical|inspection)\b',f[0],re.I)),len(f[0])))[:4]:
                if f[0] not in used:
                    t=cites.statement(f)
                    if t:lines.append('- '+t);used.add(f[0])
    if domain=='property':
        if words_match(r'\b(?:son of|daughter of|parentage|biological link|DNA test)\b',' '.join(p for p,_ in facts)):
            lines.append('- **Family relationship is an issue to investigate.** Compare contemporaneous identity/family documents and any earlier admissions with the opposing account; do not assume a DNA test is legally required or sufficient.')
        if words_match(r'\b(?:will dated|will executed|will registered|exclusive claim.{0,100}will)\b',' '.join(p for p,_ in facts)):
            lines.append('- **Title and the will may be material.** Compare the complete ownership chain, the will and the precise property described. A family relationship alone does not resolve ownership.')
    elif domain=='loan':lines.append('- **A transfer is not automatically proof of a loan.** Verify the purpose, repayment terms and any contrary explanation with the agreement, transaction trail and correspondence.')
    elif domain=='contract':lines.append('- **Check whether the claimed breach, payment balance and loss are supported separately.** Compare the actual contract, amendments, delivery/acceptance records and payments; a demand alone does not establish liability.')
    elif domain=='employment':lines.append('- **Check the applicable terms, reasons and dates.** Compare the employer’s records and the employee’s evidence before treating a disputed allegation as established.')
    elif domain=='criminal':lines.append('- **Do not treat allegations as findings.** Review the actual case papers and preserve original evidence; discuss defence or prosecution questions with qualified counsel.')
    if domain=='property' and side=='claimant':
        lines.append('- **Your preparation priority:** support the precise ownership claim with title records and, if disputed, family-relationship records; compare the prior admissions with the opposing will and denial.')
    elif domain=='property' and side=='responding':
        lines.append('- **Your preparation priority:** support the ownership basis you actually rely on, including the will if relevant; review contrary relationship evidence and any earlier admissions with counsel.')
    elif domain=='loan' and side=='claimant':
        lines.append('- **Your preparation priority:** connect the transfer to the alleged loan terms, repayment deadline and outstanding balance.')
    elif domain=='loan' and side=='responding':
        lines.append('- **Your preparation priority:** document any applicable alternative purpose, repayments or different agreed terms, rather than relying on a bare denial.')
    elif domain=='contract' and side=='claimant':
        lines.append('- **Your preparation priority:** identify each agreed obligation, the alleged breach, contemporaneous notice, payment trail, and evidence connecting each claimed loss to the dispute. Address the defence and any counterclaim separately.')
    elif domain=='contract' and side=='responding':
        lines.append('- **Your preparation priority:** establish performance, any agreed changes, acceptance and payment milestones with original records. Identify the evidence supporting each actual objection and any counterclaim.')
    lines.append('### Document checklist: what to collect or verify')
    specs=list(DOMAIN_ITEMS.get(domain,()))+list(GENERAL)
    for spec in specs:
        mentions=[f for f in facts if words_match(spec.mention,f[0])]
        existing=_file_candidates(spec,inventory,rows,cites)
        if existing:status='Potential uploaded file: '+ '; '.join(existing)
        elif mentions:
            f=max(mentions,key=lambda f:_priority(f,spec.mention))
            ref=cites.cite(f[1])
            status='Relevant issue or document mentioned in indexed records; check whether the actual supporting file is available.'+(' '+ref if ref else '')
        else:status='Not identified in the reviewed indexed text; check whether you have it and whether it is relevant.'
        lines.append(f'- **{spec.label}** — {status} {spec.purpose}')
    lines.append('### Practical preparation steps')
    lines.extend(('- Mark each contested fact with the document and page that supports or contradicts it.',
                  '- Reconcile differences in names, dates, amounts and earlier statements before relying on the records.',
                  '- Preserve originals and obtain complete/certified copies where appropriate; do not modify evidence.',
                  '- Check the latest court order for the actual issues, deadlines and stage. Have a qualified lawyer review the documents, applicable law and procedural requirements.'))
    lines.append('This is a source-based preparation checklist, not a finding that anyone is at fault or a prediction of winning or losing. Evidence requirements depend on the actual pleadings, court directions and applicable law.')
    return '\n\n'.join(lines),cites.sources
