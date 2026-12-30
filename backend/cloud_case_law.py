"""Contextual legal-reference explanations from owner-scoped indexed records.

This module never calls a provider or treats a private document as enacted law.
A legal reference in a judgment may describe an argument or another judgment;
keep the source attribution and never assert applicability from a mention alone.
"""
import re
from backend import cloud_case_summary as cs
from backend import cloud_catalog as catalog

LEGAL_NOUN = re.compile(r'\b(?:laws?|legal (?:rules?|provisions?|principles?|issues?|framework)|acts?|statutes?|sections?|articles?|regulations?)\b', re.I)
CONTEXT = re.compile(r'\b(?:in|of|for|from|to|under|about|govern(?:s|ing)?)\s+(?:(?:the|my)\s+)?(?:this|that|these|those|above|previous|uploaded|selected|my|the case|the document|the judgment|the dispute|the file|the pdf)(?:\b|$)', re.I)
REFERENCE = re.compile(r'\b(?:which|what)\s+(?:are\s+)?(?:the\s+)?(?:applicable|relevant|governing)\s+(?:laws?|acts?|sections?|articles?|legal provisions?)\b|\b(?:which|what)\s+(?:laws?|acts?|statutes?|sections?|articles?|legal provisions?)\s+(?:apply|applies|govern|are (?:applicable|relevant|mentioned|cited|involved)|is (?:applicable|relevant|mentioned|cited|involved))\b', re.I)
SPECIFIC = re.compile(r'\b(?:section|sec\.?|article|art\.?|rule|regulation)s?\s+\d+\b', re.I)
REQUEST = re.compile(r'^(?:(?:please|kindly)\s+)?(?:what|which|explain|tell me|show me|list|identify|give me|summari[sz]e)\b', re.I)
ACT_MENTION = re.compile(r'\b(?:Act|Code|Constitution|Sanhita|Adhiniyam|IPC|BNS|BNSS|CrPC|CPC|BSA|IEA|statute)\b', re.I)
REF_MENTION = re.compile(r'\b(?:sections?|articles?|rules?|regulations?)\s+\d+[a-z]?\b', re.I)
GUIDE = re.compile(r'\b(?:guide|handbook|reference|educational|study material)\b', re.I)
CONTENTS = re.compile(r'^\s*(?:table of )?contents\s*$', re.I|re.M)
TOPIC = re.compile(r'^\s*\d{1,2}[.)]\s+([^\n]{4,110})\s*$', re.M)
LEGAL_TOPIC = re.compile(r'\b(?:law|laws|constitution(?:al)?|procedure|rights?|regulation|courts?|contract|property|evidence|criminal|civil|labou?r|tax|consumer|commercial|family|legal|legislation)\b', re.I)

def requested(question):
    q=cs.clean(question)
    # Keep direct provision questions and unrelated quoted text in their
    # original retrieval flow. This route is for contextual overviews.
    return bool(len(q)<=240 and REQUEST.search(q) and LEGAL_NOUN.search(q)
                and not SPECIFIC.search(q) and (CONTEXT.search(q) or REFERENCE.search(q)))

def answer(rows):
    """Return answer and only cited private sources, in citation order."""
    rows=[r for r in rows if r.get('source_kind')=='private_case' and r.get('content')]
    if not rows:
        return ('No indexed text is available for this selected case. Upload or index the relevant document, then ask which laws or legal provisions are mentioned.', [])
    sources=[]
    def cite(row):
        if row not in sources:sources.append(row)
        return f'[S{sources.index(row)+1}]'
    def line(piece,row):
        return cs.safe_md(cs.plain_statement(piece))+' '+cite(row)

    # The contents of a legal reference guide are a better response to a broad
    # "what law is in that?" question than an arbitrary section of the guide.
    # Require an actual contents heading plus several recognizably legal topics.
    guide_row=None; guide_scope=None; contents_row=None; topics=[]
    for row in rows[:12]:
        body=row['content']
        if GUIDE.search(body):
            for piece in cs.sentences(body):
                if 20<=len(piece)<=340 and GUIDE.search(piece) and re.search(r'\b(?:reference|covers?|compilation|designed|study|educational|central laws)\b',piece,re.I):
                    guide_row=row;guide_scope=piece;break
        match=CONTENTS.search(body)
        if match:
            candidates=[cs.clean(m.group(1)) for m in TOPIC.finditer(body[match.end():])]
            if len(candidates)>=4 and sum(bool(LEGAL_TOPIC.search(x)) for x in candidates)>=4:
                contents_row=row;topics=candidates[:16]
        if guide_row and contents_row:break
    if guide_row and contents_row:
        result=['### Laws covered in this document',
                'This is a legal reference guide covering several areas of law, not one particular Act or a ruling on a case. '+cite(guide_row),
                line(guide_scope,guide_row),
                '**Topics covered** '+cite(contents_row)]
        result.extend('- '+cs.safe_md(x) for x in topics)
        result.append('Choose an Act, Article, Section or topic above and I can explain it using the selected document. The guide is a study reference; verify the current law against authoritative statutory sources.')
        return '\n\n'.join(result),sources

    # Find complete statements that expressly refer to legal provisions or
    # named enactments. Broad Act references remain references, not findings.
    # Prefer explicit numbered references and diversify across named Acts.
    candidates=[];seen=set()
    for row in rows:
        body=row['content']
        if not (ACT_MENTION.search(body) or REF_MENTION.search(body)):continue
        for piece in cs.sentences(body):
            if not 20<=len(piece)<=500:continue
            numbered=bool(REF_MENTION.search(piece))
            acts=tuple(dict.fromkeys(key for key,_ in catalog.matches(piece))) if ACT_MENTION.search(piece) else ()
            if not (acts or numbered):continue
            key=cs.clean(piece).casefold()
            if key in seen:continue
            seen.add(key)
            # Prefer explicitly named and numbered provisions over bare mentions.
            candidates.append((2*bool(acts)+2*numbered, acts, piece,row))
    candidates.sort(key=lambda x:-x[0])
    chosen=[]; used=set()
    for _,acts,piece,row in candidates:
        if acts and any(a not in used for a in acts):
            chosen.append((piece,row));used.update(acts)
        if len(chosen)==5:break
    for _,_,piece,row in candidates:
        if len(chosen)==5:break
        if (piece,row) not in chosen:chosen.append((piece,row))
    if chosen:
        result=['### Legal references in the selected documents',
                'The indexed records contain these legal references. They may be part of a party’s argument, an earlier judgment, or the court’s reasoning; a reference alone does not establish that a provision governs this dispute.']
        result.extend('- '+line(piece,row) for piece,row in chosen)
        result.append('Ask about a particular provision or the legal issue you want to understand. Verify the applicable law and its version before relying on it.')
        return '\n\n'.join(result),sources

    # Do not infer an Act/section from factual keywords alone. Show the issue
    # from the records even when they do not name legislation.
    issue=None
    for row in rows:
        for piece in cs.sentences(row['content']):
            if 25<=len(piece)<=450 and cs.opening_statement(piece):
                issue=(piece,row);break
        if issue:break
    if not issue:
        for row in rows:
            for piece in cs.sentences(row['content']):
                if 25<=len(piece)<=450 and cs.ISSUE.search(piece):
                    issue=(piece,row);break
            if issue:break
    result=['### Legal issues in the selected documents']
    if issue:result.extend(['**What the records describe:** '+line(*issue)])
    result.extend(['I could not identify a specific named law or numbered legal provision in the reviewed indexed text. That does not mean no law applies.',
                   'Tell me which issue you want to research (for example, the disputed claim or a court direction), or ask for a particular Act or Section in Legal Research.'])
    return '\n\n'.join(result),sources
