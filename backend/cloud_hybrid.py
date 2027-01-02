"""Resource-bounded retrieval ranking. No external APIs, storage, or user cache.

BM25 runs over the authorized candidate set, not over the entire database.
Concept vectors are sparse, curated retrieval hints, not learned embeddings.
"""
from collections import Counter
import math
import re
import unicodedata

# Keep equivalence groups narrow: broader associations can distort legal identity.
CONCEPTS = (
    ('dishonoured cheque','dishonored cheque','cheque bounce','bounced cheque','cheque dishonour','cheque dishonor','चेक बाउंस','धनादेश अनादर'),
    ('termination of employment','employment termination','dismissal from employment','job dismissal','नोकरीतून काढणे','नौकरी से बर्खास्तगी'),
    ('payment arrears','unpaid balance','outstanding payment','unpaid amount','थकबाकी','बकाया भुगतान'),
    ('repayment','repaid','repay','परतफेड','ऋण चुकौती'),
    ('compensation','damages','नुकसान भरपाई','मुआवजा'),
    ('limitation period','time limit for filing','limitation of suits','कालमर्यादा','परिसीमा अवधि'),
    ('right to privacy','privacy right','गोपनीयतेचा अधिकार','निजता का अधिकार'),
    ('written agreement','written contract','लिखित करार','लिखित अनुबंध'),
    ('delivery delay','delayed delivery','late delivery','वितरण में देरी','वितरणास विलंब'),
    ('electronic evidence','digital evidence','electronic record','digital record','इलेक्ट्रॉनिक पुरावा','इलेक्ट्रॉनिक साक्ष्य'),
    ('advance payment','payment in advance','अग्रिम भुगतान','आगाऊ रक्कम'),
)
def tokens(text):
    # Preserve Devanagari combining marks; Python's \w alone loses them.
    text=unicodedata.normalize('NFKC', str(text or '')).casefold()
    return re.findall(r'[^\W_]+(?:[\u0900-\u097f]+)?',text)

def normalized(text):
    return ' '.join(tokens(text))
def present(text,phrase):
    return ' '+normalized(phrase)+' ' in ' '+text+' '
def vector(text):
    norm=normalized(text)
    return frozenset(i for i,group in enumerate(CONCEPTS) if any(present(norm,p) for p in group))
def equivalent_query(question):
    """A single conservative rewrite, never for exact references or names."""
    norm=normalized(question)
    for group in CONCEPTS:
        for alias in group:
            a=normalized(alias)
            if (' ' in a or not a.isascii()) and present(norm,alias) and a!=normalized(group[0]):
                return (' '+norm+' ').replace(' '+a+' ',' '+normalized(group[0])+' ',1).strip()
    return None

class CandidateBM25:
    def __init__(self,texts):
        self.docs=[Counter(tokens(t)) for t in texts]
        self.lengths=[sum(c.values()) for c in self.docs]
        self.avg=max(1,sum(self.lengths)/max(1,len(self.docs)))
        self.df=Counter(w for doc in self.docs for w in doc)
    def score(self,index,query):
        doc=self.docs[index];n=len(self.docs)
        norm=1.2*(.25+.75*self.lengths[index]/self.avg)
        return sum(math.log1p((n-self.df[w]+.5)/(self.df[w]+.5))*(doc[w]*2.2)/(doc[w]+norm)
                   for w in set(query) if doc[w])

def rank_public(rows,question,terms,limit=8):
    """Second-stage fusion of DB order, BM25, concept similarity and proximity."""
    if not rows:return []
    query=set(terms);qvec=vector(question)
    bodies=[str(r.get('content',''))[:12000] for r in rows]
    titles=[str(r.get('filename','')) for r in rows]
    bm=CandidateBM25([t+' '+b for t,b in zip(titles,bodies)])
    lex=[bm.score(i,query) for i in range(len(rows))]
    peak=max(max(lex),1e-9)
    scores=[]
    for i,(body,title) in enumerate(zip(bodies,titles)):
        b=set(tokens(body));t=set(tokens(title))
        local=max((len(query & set(tokens(s))) for s in re.split(r'[.!?\n।]',body)),default=0)
        v=vector(body+' '+title)
        cosine=len(qvec&v)/math.sqrt(len(qvec)*len(v)) if qvec and v else 0
        # Lexical and sentence evidence dominate. Concept matching only boosts.
        score=3*len(query&b)+2*local+2*len(query&t)+2*lex[i]/peak+1.5*cosine+.25/(1+i)
        scores.append(score)
    pending=list(range(len(rows)));counts=Counter();out=[]
    while pending and len(out)<limit:
        i=max(pending,key=lambda j:(scores[j]-1.5*counts[rows[j].get('source_id')],-j))
        pending.remove(i);row=rows[i];out.append(row);counts[row.get('source_id')]+=1
    return out
