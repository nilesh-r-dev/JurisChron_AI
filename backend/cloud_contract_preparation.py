"""Case-specific evidence preparation for structured contract dossiers.
Uses only the caller's owner-scoped indexed records; no hosted inference,
legal merits prediction, or inference that a document has been authenticated.
"""
import re
from backend import cloud_case_summary as cs, cloud_case_narrative as narrative

CLAIMANT={'plaintiff','petitioner','claimant','complainant','appellant'}
NO_RESULT=re.compile(r'\b(?:does not decide|no final decree|no final (?:judgment|decision)|remains pending|does not determine)\b',re.I)

def response_mode(question):
    """Choose a narrower answer only for an explicitly narrow question."""
    q=str(question or '').strip().lower()
    if re.search(r'\b(?:win|lose|strategy|strengths? and weaknesses|full (?:review|analysis)|what i need to do|what should i do)\b',q):
        return 'full'
    if re.search(r'\b(?:cross[- ]examination|questions (?:to ask|should i ask (?:the )?(?:opponent|supplier|buyer|witness|engineer)|for (?:the )?(?:opponent|supplier|buyer|witness|engineer)))\b',q):
        return 'questions'
    if re.search(r'\b(?:counterarguments?|opposing arguments?|opponent.s arguments?)\b',q):
        return 'arguments'
    if re.search(r'\b(?:documents?|evidence|records?)\b',q) and re.search(r'\b(?:collect|checklist|required|needed|missing|need|submit|bring|provide)\b',q) and not re.search(r'\b(?:weakness|weak|risk|mistake|strengthen)\w*\b',q):
        return 'documents'
    if cs.is_followup(q):
        return 'simple'
    return 'full'


def build(question,rows,inventory,facts,scope,role,cites,identity_note=None,focused=False):
    if scope!='primary' or not role:return None
    allowed={i for _,ids in facts for i in ids}
    sections=[d for d in narrative.doc_sections(rows) if d['i'] in allowed]
    sections.sort(key=lambda d:d['date'])
    def group(kind):return [d for d in sections if d['kind']==kind]
    if not group('Purchase agreement') or len({d['kind'] for d in sections})<3:return None
    # Avoid combining different purchase agreements from the same workspace.
    # A case-specific payment comparison needs one identifiable agreement.
    if len(group('Purchase agreement'))!=1:return None
    claiming=role in CLAIMANT
    mode=response_mode(question)
    issues=[]
    def find(kinds,pattern,reverse=False):
        if isinstance(kinds,str):kinds=(kinds,)
        for d in (reversed(sections) if reverse else sections):
            if d['kind'] in kinds:
                for p in d['statements']:
                    if re.search(pattern,p,re.I):return d,p
        return None
    def find_many(kinds,pattern,limit=3):
        return [(d,p) for d in sections if d['kind'] in kinds for p in d['statements'] if re.search(pattern,p,re.I)][:limit]
    def linked(f):
        if not f:return ''
        d,p=f;ref=cites.cite((d['i'],))
        return cs.safe_md(cs.plain_statement(p))+' '+ref if ref else ''
    def table(kind,labels,latest=False):
        ds=group(kind)
        for d in (reversed(ds) if latest else ds):
            p=narrative.table_statement(d,labels)
            if p:return d,p
        return None
    def timed(f):
        if not f:return None
        d,p=f
        return d,d['date'].strftime('%d %B %Y')+' — '+p
    def join(facts):
        result=[];seen=set()
        for f in facts:
            if not f or f[1] in seen:continue
            seen.add(f[1]);v=linked(f)
            if v:result.append(v)
        return ' '.join(result)
    def block(heading, evidence, action, docs, priority, reason, questions):
        # Link every question and recommendation to an actually retrieved
        # issue. A priority is about evidence work, never likelihood of loss.
        if not any(evidence):return
        issues.append((heading,evidence,action,docs,priority,reason,questions))
    def render_issue(issue):
        heading,evidence,action,docs,priority,reason,questions=issue
        shown=join(evidence)
        if not shown:return
        refs=' '.join(dict.fromkeys(re.findall(r'\[S\d+\]',shown)))
        if mode=='documents':
            lines.append('#### '+heading+' — '+priority+' priority')
            lines.append('**Documents to prepare:** '+docs)
            lines.append('**Reason:** '+reason+' '+refs)
            lines.append('**How to use the evidence:** '+action)
            return
        if mode=='arguments':
            lines.append('#### '+heading)
            lines.append('**Recorded claims and evidence:** '+shown)
            lines.append('**How to address the dispute:** '+action)
            return
        if mode=='questions':
            lines.append('#### '+heading)
            lines.append('**Evidence to review:** '+shown)
            lines.extend('- '+q for q in questions)
            return
        if mode=='simple':
            # Provide selected factual anchors as well as a short practical explanation.
            anchors=join(evidence[:2])
            lines.append('- **'+heading+':** '+anchors+' '+reason+' '+refs)
            return
        lines.append('#### '+heading+' — '+priority+' priority')
        lines.append('**Why it matters:** '+reason)
        lines.append('**What the records show:**')
        shown_items=list(dict.fromkeys(linked(f) for f in evidence if f))
        lines.extend('- '+v for v in shown_items if v)
        lines.append('**What to do:** '+action)
        lines.append('**Documents to prepare:** '+docs)
    lines=['### '+({'documents':'Required evidence and document checklist','questions':'Questions to review with your lawyer','arguments':'Opposing arguments and evidence-based responses','simple':'Case preparation in simple language'}.get(mode,'Where your case may be weak' if focused else 'Case preparation and evidence review'))]
    if identity_note:lines.append(identity_note)
    lines.append('**'+('Review for' if focused else 'Your stated role')+':** '+role.title()+'.')
    lines.append('I am focusing on your recorded side, including points the opposing party can challenge. No document or strategy can guarantee a court result.')
    if inventory:
        ready=sum(1 for d in inventory if d.get('index_status') in ('ready','partial') and d.get('chunks'))
        lines.append(f'**Indexed files reviewed:** {ready} of {len(inventory)}. A reference or transcription in a case bundle is not proof that you have the original.')
        pending=[cs.safe_md(str(d.get('filename',''))) for d in inventory if d.get('index_status')!='ready' or not d.get('chunks')]
        if pending:lines.append('Complete indexing and inspect these files: '+', '.join(pending[:5])+'.')
    claim=group('Claim filed');defence=group('Defence and counterclaim')
    issue=find('Court directions',r'\b(?:the dispute concerns|case concerns|issue concerns)\b',True)
    issue=issue or find('Claim filed',r'\b(?:seeks monetary relief|seeks .*relief)\b') or find('Purchase agreement',r'\b(?:parties agree|contract value)\b')
    if issue:
        text=linked(issue)
        if text:lines+=['#### Main dispute',text]

    # Read the latest dated order before ranking any strategy or missing
    # documents. Distinguish obligations for this side from both-party orders.
    orders=group('Court directions')
    if orders:
        latest=orders[-1]
        applicable=r'\b(?:'+('|'.join(CLAIMANT) if claiming else r'defendant|respondent|accused|opposite party')+r')\b'
        own=[];other=[];joint=[];limits=[];status=[]
        for p in latest['statements']:
            if re.search(r'\b(?:listed for|is listed|next hearing|no final|does not decide|does not determine)\b',p,re.I):status.append((latest,p))
            elif re.search(r'\b(?:neither party|not dispose|not materially alter|preserve)\b',p,re.I):limits.append((latest,p))
            elif re.search(r'\b(?:shall|must|directed|ordered)\b',p,re.I):
                if re.search(r'\b(?:both parties|the parties|each party|parties shall)\b',p,re.I):joint.append((latest,p))
                elif re.search(applicable,p,re.I):own.append((latest,p))
                elif re.search(r'\b(?:plaintiff|petitioner|claimant|complainant|appellant|defendant|respondent|accused|opposite party)\b',p,re.I):other.append((latest,p))
        if own or joint or limits or status:
            lines.append('### First priority — follow the latest recorded court order')
            lines.append('**Order dated '+latest['date'].strftime('%d %B %Y')+'**')
            for label,seq in (('Required from your side',own),('Required from both sides',joint),('Required from the opposing side',other),('Preservation directions',limits),('Recorded status and listing',status)):
                if mode=='simple' and label=='Required from the opposing side':continue
                text=join(seq[:1] if mode=='simple' else seq[:4])
                if text:lines.append('**'+label+':** '+text)
            lines.append('Check with your lawyer whether each direction was complied with, and obtain the subsequent order sheet. Dates listed in this file are not proof of the present hearing schedule. Do not alter or discard evidence; follow the actual court directions.')
    agreement='Purchase agreement'
    # Delivery obligation vs alleged extension, with actual dates and
    # contemporary evidence rather than treating an allegation as an admission.
    deadline=find(agreement,r'\b(?:shall deliver|delivery (?:date|deadline)|delivery by)\b')
    if not deadline:deadline=find('Delivery record',r'\b(?:specified delivery|agreed delivery|delivery deadline)\b')
    delay=find('Delivery record',r'\b(?:arrival .*days after|delayed delivery|delivery occurred)\b') or find('Claim filed',r'\b(?:delivery occurred|delivery .*late)\b')
    extension=find('Defence and counterclaim',r'\b(?:orally agreed|verbally agreed|revised dispatch schedule|revised delivery schedule)\b') or find('Reply to notice',r'\b(?:orally agreed|verbally agreed|revised schedule)\b')
    no_extension=find(('Defence and counterclaim','Reply to notice'),r'\b(?:no written .*agreement|written extension .*not attached)\b')
    written=find(agreement,r'\b(?:extension .*writing|extension .*written)\b')
    block('Delivery date and any agreed extension',[deadline,timed(delay) if delay and delay[0]['kind']=='Delivery record' else delay,extension,no_extension,written],
          'Establish the agreed deadline, actual receipt date and whether any extension was genuinely agreed. Address the supplier’s account with the complete contemporaneous correspondence; an absence of a written extension in this bundle does not prove no extension existed.' if claiming else
          'Support the actual dispatch/delivery dates and any alleged extension with the complete correspondence and dispatch record. Do not rely on an unsupported oral-extension assertion.',
          'Original signed purchase order and amendments; dispatch records, delivery challan and gate/receipt register; complete email/message records about any revised date.',
          'High' if extension or no_extension else 'Medium',
          'The agreed delivery deadline, actual delivery and any valid extension must be reconciled.',
          ('What contemporaneous record fixes the original delivery date?', 'Was a revised date agreed, by whom, and how was it documented?', 'What does the signed delivery acknowledgment actually confirm?'))
    # Explicit contract performance and measured results; causation and
    # test conditions are distinct (not a declaration of manufacturing defect).
    target=find(agreement,r'\b(?:shall achieve|minimum output|at least .* per minute)\b')
    quality=find(agreement,r'\b(?:failed seals shall|maximum .*fail|shall not exceed)\b')
    trial=table('Production trial',r'output|throughput|seal')
    service=table('Service visit',r'output|throughput|seal')
    inspection=table('Inspection',r'output|throughput|seal')
    cause=find('Defence and counterclaim',r'\b(?:suitable film|stable voltage|disputes .*trial)\b')
    gap=find('Production trial',r'\b(?:bundle does not contain|missing .*data|no .*logger)\b')
    limitation=find('Inspection',r'\b(?:did not determine|not describe.*joint)\b')
    block('Performance and technical cause',[target,quality,timed(trial),timed(service),timed(inspection),cause,gap,limitation],
          'The measured output/quality must be compared under the agreed test conditions. Address the film, voltage and test-method defence with contemporaneous measurements. Ask counsel about arranging an agreed or court-directed neutral inspection; do not alter the machine to run a new test without following court directions.' if claiming else
          'Document why the tests may not reflect contractual operating conditions. Provide reliable film specifications, electrical data, service records and calibration results; do not assert buyer fault without supporting measurements. Ask counsel about an agreed or court-directed neutral inspection.',
          'Original signed trial sheets, full recorded test video if available, raw controller logs, calibrated voltage logger readings, agreed film specification and lot evidence, engineer’s inspection report and technician/service notes.',
          'High' if cause or gap or limitation else 'Medium',
          'Performance measurements are important, but the reason for any shortfall and the test conditions must be established separately.',
          ('How was accepted output measured, and were stoppages included?', 'What evidence shows the film and electrical supply met the agreed conditions?', 'What did the technician or independent inspector actually measure, and what cause remained unresolved?'))
    # Acceptance milestones and payment claims. Read amounts exactly as
    # recorded instead of computing an amount or inferring liability.
    milestones=find('Installation record',r'\b(?:payment milestone|requires both installation and written acceptance)\b') or find('Claim filed',r'\b(?:balance was payable|payment .*stages)\b')
    acceptance=find(agreement,r'\bphysical delivery.*unconditional written acceptance\b') or find(agreement,r'\bwritten acceptance shall be signed\b')
    blank=find(('Installation record','Production trial'),r'\b(?:acceptance (?:section|box) is blank|acceptance certificate .*not signed)\b')
    use=find('Defence and counterclaim',r'\b(?:operation .*amounted to acceptance|operation .*acceptance)\b')
    paid=table('Payment record',r'debit amount') or find('Defence and counterclaim',r'\b(?:receipt of INR .*advance is admitted)\b')
    balance=table('Defence and counterclaim',r'balance claimed') or find('Defence and counterclaim',r'\b(?:claims .*outstanding|claims .*balance)\b')
    block('Acceptance and the unpaid balance',[acceptance,milestones,blank,use,timed(paid),balance],
          'Separate physical delivery, installation attendance and actual written acceptance. Identify who was authorized to sign, check all versions of the acceptance record and reconcile each contractual payment milestone. Ask your lawyer to address the counterclaim point by point.' if claiming else
          'Establish which payment conditions were satisfied. Produce any signed acceptance and evidence of the required operating period; confront the blank or reserved fields and reconcile the outstanding sum against the advance.',
          'Original commissioning and acceptance records (including blank or disputed fields); signatory authorization; attendance/service records; purchase order and milestone schedule; invoices, bank debit records and payment ledger; written statement and counterclaim.',
          'High' if blank or use or balance else 'Medium',
          'Check the actual contractual milestones and whether installation, operation or a separate acceptance certificate satisfies them.',
          ('Which contractual payment conditions were actually satisfied?', 'Who signed each record and were they authorized to accept the equipment?', 'What original record supports the balance claimed?'))
    # Actual loss, need and causal proof. Never imply that an invoice
    # establishes payment, recoverability, or a final damages amount.
    claim_fig=table('Claim filed',r'advance refund|corrective work|rental|principal total sought') or table('Demand notice',r'advance|corrective|rental|total demand')
    expense=find('Expense records',r'\b(?:combined amount|both expenses are claimed)\b')
    objection=find('Expense records',r'\b(?:supplier contends|denies responsibility|disputes the necessity)\b')
    changed=find('Claim filed',r'\b(?:third.party corrective work was performed before|joint court.directed inspection)\b')
    loss_gap=find('Expense records',r'\b(?:does not contain|omissions are relevant)\b')
    block('Refund, repair and rental claims',[claim_fig,expense,objection,changed,loss_gap],
          'Reconcile the refund and each other amount separately. Verify actual payment, necessity and connection to the machine dispute, and address the objection that repairs changed the equipment before joint inspection. Preserve the original condition records and replaced parts; discuss the appropriate remedy and evidence with counsel.' if claiming else
          'Review each amount claimed against the contract and original bills and payment proof. Identify the evidence for any specific objection to necessity, attribution or calculation; do not treat disputed expenditure as automatically invalid.',
          'Original repair and rental invoices or certified copies as directed by the court; proof of payment, rental agreement, work orders, production/downtime logs, chronology of third-party repairs and inspection evidence; photographs and preserved replaced parts if available.',
          'High' if objection or changed or loss_gap else 'Medium',
          'Amounts claimed, amounts actually paid, and losses caused by the disputed breach are separate evidentiary questions.',
          ('Which invoices were actually paid and where is the bank or ledger proof?', 'What evidence connects each repair or rental to the disputed performance?', 'What records preserve the condition before any third-party work?'))
    # Show stronger documented items separately from allegations so the
    # user's side does not mistake a favourable record for a finding.
    admitted=find('Defence and counterclaim',r'\b(?:receipt of INR .*advance is admitted|admits receipt|admitted receipt)\b')
    support=[]
    if claiming:
        for label,f in (('Advance acknowledged by the other side',admitted),('Actual delivery evidence',delay if delay and delay[0]['kind']=='Delivery record' else None),('Recorded test results',timed(trial)),('Unresolved acceptance field',blank)):
            if f:support.append((label,f))
    else:
        for label,f in (('Payment record',paid),('Service record',timed(service)),('Recorded competing explanation',cause),('Claimed balance',balance)):
            if f:support.append((label,f))
    if mode=='full' and support:
        lines.append('### Evidence that may help your side')
        for label,f in support:
            v=linked(f)
            if v:lines.append('- **'+label+':** '+v)
        lines.append('This material is worth investigating; it does not establish liability or a court finding.')
    if issues:
        lines.append({'documents':'### Document collection priorities','questions':'### Questions to prepare (not witness coaching)','arguments':'### Disputed issues and possible responses','simple':'### What matters most','full':'### What you need to prove and where the other side may challenge you'}[mode])
        if mode=='full':
            lines.append('Priority reflects evidence gaps and disputed issues, not a prediction of winning or losing.')
        if mode=='questions':
            lines.append('Use these as fact-checking prompts for counsel; use the actual records and do not suggest answers to witnesses.')
        for issue in sorted(issues,key=lambda x:0 if x[4]=='High' else 1):
            render_issue(issue)
    # Top source-specific missing records, clearly distinguished from
    # recommended originals and not inferred merely from a filename.
    missing=join([gap,loss_gap,no_extension,find('Defence and counterclaim',r'\b(?:acceptance certificate is not enclosed)\b')])
    if missing and mode not in ('simple','questions','arguments'):
        lines+=['### Records specifically missing or unconfirmed in the reviewed file',missing,
                'These gaps are recorded in the available documents. Check whether separate originals exist and make a checklist of what is held, missing or still disputed. Do not mark a document as absent merely because its filename is not in the workspace.']
    lines+=['### Next steps','- Obtain the most recent order and confirm compliance with earlier directions with counsel.',
            '- Match each disputed issue to its original supporting record and the opposing party’s response.',
            '- Preserve the machine, original records and communications; arrange lawful evidence collection through counsel.',
            '- Ask counsel to review the claim, counterclaim, evidence gaps and available remedies before deciding what to file. No outcome is guaranteed.']
    return '\n\n'.join(lines),cites.sources
