"""Private, automatic retrieval and explicit feedback memory.

Never invokes a model or network service. Every private lookup is owner-scoped;
feedback is scoped to the signed-in account, not shared with other users.
"""
import re
from backend.cloud_case_summary import clean, safe_md, sentences, trim, complete_text, is_followup
from backend.cloud_shared import clean_pdf, page_is_index, FOOTNOTE, clean_generated, acceptable_explanation

STOP=set('what who when where why how which tell explain please show about this that the and are was were is of to in for on a an i me my do does can could would you it give definition define meaning means detail details detailed exact exactly elaborate describe example examples briefly brief summary summarize summarise list write information learn learned saved document documents pdf file files from according knowledge studio relevant'.split())
VOLATILE=re.compile(r"\b(?:today|tomorrow|yesterday|current(?:ly)?|latest|recent|now|this (?:week|month|year)|news|weather|price|time|rate|schedule|forecast|available|updated|newest|my|mine|our|your previous|above|earlier|continue|that|those|these|it|its|they|them)\b",re.I)
PUBLIC={'public_law','public_judgment'}

def key(q):
    return ' '.join(str(q).casefold().split()).rstrip(' ?!.')

def words(q):
    return list(dict.fromkeys(w for w in re.findall(r'[^\W_]+',q.casefold()) if w not in STOP and 2<=len(w)<=80))

def owner(c,uid):
    c.execute('SELECT 1 AS ok FROM jc_cloud.workspace_admins WHERE user_id=%s',(uid,))
    return c.fetchone() is not None

def lookup(c,uid,question,*,owner_verified=False,allow_documents=True):
    if not owner_verified and not owner(c,uid):
        return None
    c.execute("""WITH q AS (SELECT %s::uuid AS uid,%s::text AS question_key),
        n AS (SELECT uid,question_key,
          regexp_replace(question_key,'^(what (is|are)|define|explain|describe|tell me about) (an? |the )?','') AS concept FROM q)
        SELECT s.id,s.studio_metadata,s.status FROM jc_cloud.knowledge_sources s CROSS JOIN n
        WHERE s.created_by=n.uid AND s.studio_metadata->>'kind'='lesson'
        AND s.status IN ('draft','archived','published')
        AND (s.studio_metadata->>'question_key'=n.question_key OR
          (length(n.concept)>=4 AND n.question_key<>n.concept
           AND s.studio_metadata->>'question_key' ~ '^(what (is|are)|define|explain|describe|tell me about) '
           AND regexp_replace(s.studio_metadata->>'question_key','^(what (is|are)|define|explain|describe|tell me about) (an? |the )?','')=n.concept))
        ORDER BY (s.studio_metadata->>'question_key'=n.question_key) DESC,s.created_at DESC,s.id LIMIT 1""",(uid,key(question)))
    lesson=c.fetchone()
    if lesson:
        m=lesson['studio_metadata']
        return {'answer':m['answer'],'state':{'archived':'private'}.get(lesson['status'],lesson['status']),
                'sources':[{'source_kind':'private_learning','filename':m['question'],
                            'source_id':str(lesson['id']),'chunk_no':0,
                            'source_reference':'Saved teaching entry','content':m['answer'][:3000]}]}
    if not allow_documents:
        return None
    terms=words(question)[:16]
    if not terms or (len(terms)==1 and len(terms[0])<4):
        return None
    # Require ALL meaningful terms, never a broad OR that returns unrelated
    # documents. Only private Studio documents belonging to this owner.
    c.execute("""WITH q AS (SELECT string_agg(quote_literal(t),' & ')::tsquery AS query FROM unnest(%s::text[]) t)
        SELECT s.id,s.title,s.status,k.chunk_no,k.locator,left(k.content,3000) AS text
        FROM jc_cloud.knowledge_sources s JOIN jc_cloud.knowledge_chunks k ON k.source_id=s.id CROSS JOIN q
        WHERE s.created_by=%s AND s.studio_metadata->>'kind'='document'
        AND s.status IN ('draft','archived','published') AND k.search_vector @@ q.query
        ORDER BY ts_rank_cd(k.search_vector,q.query,32) DESC,s.id,k.chunk_no LIMIT 8""",(terms,uid))
    rows=c.fetchall()
    # Reject weak matches: a lone generic word buried once in a document is
    # not sufficient evidence. Multiword matching still requires exact terms.
    if len(terms)==1:
        word=terms[0]
        pat=re.compile(r'(?<!\w)'+re.escape(word)+r'(?!\w)',re.I)
        rows=[r for r in rows if pat.search(r['title']) or len(pat.findall(r['text']))>=2]
    sources=[];pieces=[];seen=set()
    required=set(terms)
    for r in rows:
        if page_is_index(r['text']):continue
        text='\n'.join(line for line in clean_pdf(r['text']).splitlines() if not FOOTNOTE.match(line))
        candidates=sentences(complete_text(text))
        ranked=sorted(candidates,key=lambda p:(-len(required & set(words(p))),-min(len(p),350))) 
        good=[p for p in ranked if required <= set(words(p)) and not re.match(r'^(?:APPENDIX|CONTENTS|THE CONSTITUTION OF INDIA|(?:PDF )?PAGE)\b',clean(p),re.I) and len(words(p))>=5]
        if not good:continue
        # A source chunk must support all requested search terms before it
        # becomes a local answer. Do not infer facts absent from the text.
        if not required <= set(words(r['text'])):continue
        i=len(sources)+1
        source={'source_kind':'private_learning','source_id':str(r['id']),
                'filename':r['title'],'source_reference':r['locator'],'content':r['text'],'chunk_no':r['chunk_no']}
        chosen=[]
        for p in good[:1]:
            p=re.sub(r'[\uf000-\uf8ff]+','',clean(p)).strip()
            if p.casefold() not in seen:
                seen.add(p.casefold());chosen.append('- '+safe_md(trim(p,650))+f' [S{i}]')
        if not chosen:continue
        sources.append(source);pieces.extend(chosen)
        if len(sources)>=3:break
    if not sources:return None
    return {'answer':'### Relevant passages from your notes\n\n'+'\n\n'.join(pieces),'sources':sources}

def reusable(c,uid,question,current_sources,legal=False):
    """Reuse recent explicitly liked exact questions, including public-source
    answers only when the same approved evidence has just been retrieved."""
    if is_followup(question) or VOLATILE.search(question) or not key(question):
        return None
    if legal and not current_sources:return None
    if any(s.get('source_kind') not in PUBLIC for s in current_sources):return None
    c.execute("""SELECT t.answer,t.status,t.sources,f.rating
        FROM jc_cloud.feedback f JOIN jc_cloud.turns t
        ON t.id=f.turn_id AND t.owner_id=f.owner_id
        JOIN jc_cloud.sessions s ON s.id=t.session_id AND s.owner_id=t.owner_id
        WHERE f.owner_id=%s AND s.case_id IS NULL
        AND t.created_at>now()-interval '7 days'
        AND rtrim(regexp_replace(lower(btrim(t.question)), '[[:space:]]+', ' ', 'g'), ' ?!.')=%s
        ORDER BY f.updated_at DESC,t.id DESC LIMIT 1""",(uid,key(question)))
    r=c.fetchone()
    if not r or r['rating']!='up' or r['status']!='draft':return None
    if r.get('sources')!=current_sources:return None
    answer=r.get('answer')
    if not isinstance(answer,str) or not answer.strip() or len(answer)>10000:return None
    result=clean_generated(answer)
    if not result or not acceptable_explanation(result,current_sources,question):return None
    refs=re.findall(r'\[S(\d+)\]',result)
    if current_sources and (not refs or any(len(n)>3 or not 1<=int(n)<=len(current_sources) for n in refs)):return None
    if not current_sources and refs:return None
    return result
