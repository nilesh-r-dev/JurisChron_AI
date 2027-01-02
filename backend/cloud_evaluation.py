"""Transparent retrieval metrics on pre-labelled fixtures. No provider calls."""
import math
from statistics import mean

def metrics(retrieved,relevant,k=5):
    if not isinstance(k,int) or k<1:raise ValueError('k must be positive')
    relevant=set(relevant)
    if not relevant:raise ValueError('Each benchmark question needs relevance labels')
    # Do not award duplicate documents more than once.
    top=list(dict.fromkeys(retrieved))[:k]
    hits=[int(item in relevant) for item in top]
    dcg=sum(hit/math.log2(i+2) for i,hit in enumerate(hits))
    ideal=sum(1/math.log2(i+2) for i in range(min(k,len(relevant))))
    return {'precision_at_k':sum(hits)/k,'recall_at_k':sum(hits)/len(relevant),
            'mrr_at_k':next((1/(i+1) for i,h in enumerate(hits) if h),0.0),
            'ndcg_at_k':dcg/ideal}

def aggregate(rows):
    if not rows:raise ValueError('No labelled queries')
    return {key:round(mean(r[key] for r in rows),6) for key in rows[0]}
