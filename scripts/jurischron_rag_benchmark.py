"""Run locally: python -m scripts.jurischron_rag_benchmark

Optional --dataset accepts explicit human-labelled synthetic/public fixtures.
Optional --embedding-model and --reranker-model accept LOCAL model directories
only. No downloads, no database connections, no prompts sent outside machine.
"""
import argparse
import json
import os
import time
from pathlib import Path
from backend.cloud_hybrid import CandidateBM25,rank_public,tokens
from backend.cloud_evaluation import aggregate,metrics

FIXTURE={
 "passages":[
 {"id":"p1","text":"Synthetic contract example: written acceptance is required before the second payment milestone."},
 {"id":"p2","text":"Synthetic file: payment processed on 5 February and dispatch was recorded."},
 {"id":"p3","text":"Synthetic technical sheet: installed machine delivered after deadline; delayed delivery is disputed."},
 {"id":"p4","text":"Synthetic property case: ownership is disputed and a certified will is requested."},
 {"id":"p5","text":"Synthetic inspection: accepted throughput was 28 units per minute, compared with a contractual target of 40."},
 {"id":"p6","text":"Synthetic legal teaching note: electronic evidence may contain a digital record."},
 {"id":"p7","text":"Synthetic hearing record: the trial court adjourned for a reply and scheduled another date."},
 {"id":"p8","text":"Synthetic email: buyer requested repayment of an advance; refund is contested."},
 {"id":"p9","text":"Synthetic estate case: affidavit on relationship was produced before the court."},
 {"id":"p10","text":"Synthetic service ticket: technician measured seal failures and suspected voltage variation."}],
 "queries":[
 {"question":"written acceptance payment milestone","relevant":["p1"]},
 {"question":"delayed delivery","relevant":["p3"]},
 {"question":"throughput target","relevant":["p5"]},
 {"question":"digital record electronic evidence","relevant":["p6"]},
 {"question":"property ownership will","relevant":["p4"]},
 {"question":"repayment advance refund","relevant":["p8"]},
 {"question":"technician voltage seal failures","relevant":["p10"]},
 {"question":"hearing court adjourned","relevant":["p7"]}]
}

def run(dataset,k=3,embedding_model=None,reranker_model=None):
    docs=dataset['passages'];queries=dataset['queries']
    if not docs or len(docs)>2000 or not queries or len(queries)>500:raise ValueError('Use a bounded labelled dataset')
    ids=[d['id'] for d in docs]
    if len(set(ids))!=len(ids):raise ValueError('Duplicate passage IDs')
    for q in queries:
        if not set(q['relevant'])<=set(ids):raise ValueError('Unknown relevance label')
    texts=[d['text'] for d in docs]
    bm=CandidateBM25(texts)
    rows=[{'source_id':d['id'],'filename':'','content':d['text']} for d in docs]
    results={'bm25':[],'hybrid':[]};times={name:[] for name in results}
    emb=reranker=vectors=None
    if embedding_model or reranker_model:
        # Fail rather than silently downloading weights or enabling remote code.
        os.environ['HF_HUB_OFFLINE']='1';os.environ['TRANSFORMERS_OFFLINE']='1'
        from sentence_transformers import SentenceTransformer,CrossEncoder
        if embedding_model:
            if not Path(embedding_model).is_dir():raise ValueError('Provide a local embedding model directory')
            emb=SentenceTransformer(embedding_model,device='cpu',local_files_only=True,trust_remote_code=False)
            vectors=emb.encode(texts,normalize_embeddings=True,show_progress_bar=False)
            results['neural_vector']=[];times['neural_vector']=[]
        if reranker_model:
            if not Path(reranker_model).is_dir():raise ValueError('Provide a local reranker directory')
            reranker=CrossEncoder(reranker_model,device='cpu',local_files_only=True,trust_remote_code=False)
            results['cross_encoder']=[];times['cross_encoder']=[]
    for q in queries:
        question=q['question'];terms=set(tokens(question));truth=q['relevant']
        started=time.perf_counter()
        baseline=sorted(range(len(ids)),key=lambda i:(-bm.score(i,terms),i))
        results['bm25'].append(metrics([ids[i] for i in baseline],truth,k))
        times['bm25'].append((time.perf_counter()-started)*1000)
        started=time.perf_counter()
        ranked=rank_public(rows,question,terms,limit=max(k, min(24,len(rows))))
        results['hybrid'].append(metrics([r['source_id'] for r in ranked],truth,k))
        times['hybrid'].append((time.perf_counter()-started)*1000)
        if emb is not None:
            started=time.perf_counter()
            query=emb.encode([question],normalize_embeddings=True,show_progress_bar=False)[0]
            order=(vectors @ query).argsort()[::-1].tolist()
            results['neural_vector'].append(metrics([ids[i] for i in order],truth,k))
            times['neural_vector'].append((time.perf_counter()-started)*1000)
        if reranker is not None:
            started=time.perf_counter()
            candidates=ranked[:min(24,len(ranked))]
            scores=reranker.predict([(question,r['content']) for r in candidates],show_progress_bar=False)
            order=sorted(range(len(candidates)),key=lambda i:-float(scores[i]))
            results['cross_encoder'].append(metrics([candidates[i]['source_id'] for i in order],truth,k))
            times['cross_encoder'].append((time.perf_counter()-started)*1000)
    return {'queries':len(queries),'passages':len(docs),'k':k,'metrics':{
        name:{**aggregate(values),'mean_retrieval_ms':round(sum(times[name])/len(times[name]),3)}
        for name,values in results.items()}}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--dataset',type=Path);p.add_argument('--k',type=int,default=3)
    p.add_argument('--embedding-model');p.add_argument('--reranker-model');a=p.parse_args()
    if a.k<1 or a.k>24:p.error('Choose k between 1 and 24')
    data=json.loads(a.dataset.read_text(encoding='utf-8')) if a.dataset else FIXTURE
    print(json.dumps({'dataset':'user-labelled local file' if a.dataset else 'synthetic smoke fixture, not a legal accuracy benchmark',
                      **run(data,a.k,a.embedding_model,a.reranker_model)},indent=2))
if __name__=='__main__':main()
