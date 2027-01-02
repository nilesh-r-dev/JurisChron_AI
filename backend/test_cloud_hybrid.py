import io
import unittest
from unittest.mock import patch
from PIL import Image
from backend import cloud_hybrid as h,cloud_shared as shared
from backend.cloud_evaluation import metrics
from backend.cloud_retrieval import extract_bounded
from backend.test_cloud_ocr import fixture

class TestHybrid(unittest.TestCase):
    def test_bm25_rare_and_normalization(self):
        bm=h.CandidateBM25(['refund refund requested','refund '+('administrative '*100),'other subject'])
        self.assertGreater(bm.score(0,['refund']),bm.score(1,['refund']))
        self.assertEqual(bm.score(2,['refund']),0)
    def test_rank_combines_sentence_evidence_with_source_diversity(self):
        rows=[{'source_id':'a','content':'Payment record. A delay is described.'},
              {'source_id':'b','content':'Delayed delivery is a documented complaint.'},
              {'source_id':'c','content':'Unrelated receipt.'}]
        self.assertEqual(h.rank_public(rows,'delayed delivery',['delayed','delivery'])[0]['source_id'],'b')
    def test_concepts_multilingual(self):
        self.assertTrue(h.vector('चेक बाउंस') & h.vector('dishonoured cheque'))
        self.assertEqual(h.equivalent_query('चेक बाउंस'), 'dishonoured cheque')
    def test_reference_and_missing_source_guard(self):
        from backend.test_cloud_shared import Cursor
        for q in ('Section 999','IPC Section 999','Constitution Article 999'):
            c=Cursor();self.assertEqual(shared.search(c,q),[])
        c=Cursor();self.assertEqual(shared.search(c,'job dismissal','all'),[])
        self.assertLessEqual(len(c.calls),4)
        for sql,args in c.calls:
            self.assertIn("s.status='published'",sql)
            self.assertIn("workspace_admins",sql)
    def test_metric_known_values(self):
        r=metrics(['a','a','b'],['b','c'],3)
        self.assertAlmostEqual(r['precision_at_k'],1/3)
        self.assertEqual(r['recall_at_k'],.5)
        self.assertEqual(r['mrr_at_k'],.5)
    def test_scanned_pdf_real_worker(self):
        image=Image.open(io.BytesIO(fixture('PNG'))).convert('RGB')
        b=io.BytesIO();image.save(b,'PDF',save_all=True,append_images=[image])
        got=extract_bounded(b.getvalue(),'application/pdf')
        self.assertIn(got['index_status'],('ready','partial'))
        self.assertEqual({c['page_no'] for c in got['chunks']},{1,2})
        self.assertIn('150000',' '.join(c['content'] for c in got['chunks']))
    def test_scanned_pdf_page_cap(self):
        image=Image.open(io.BytesIO(fixture('PNG'))).convert('RGB')
        b=io.BytesIO();image.save(b,'PDF',save_all=True,append_images=[image]*3)
        got=extract_bounded(b.getvalue(),'application/pdf')
        self.assertEqual(got['index_status'],'partial')
        self.assertEqual({c['page_no'] for c in got['chunks']},{1,2,3})

class TestGraph(unittest.TestCase):
    def test_graph_uses_approved_source_rows_only(self):
        from backend.cloud_research_graph import public_graph
        row={'source_kind':'public_judgment','source_url':'https://example.gov.in/synthetic.pdf','source_id':'fixture','chunk_no':1,'filename':'Synthetic judgment','content':'The record mentions Article 21 of the Constitution of India.'}
        graph=public_graph([row,{**row,'source_id':'private','source_kind':'private_case'},{**row,'source_id':'bad','source_url':'https://example.com'}])
        self.assertEqual(len(graph['edges']),1)
        self.assertEqual(graph['edges'][0]['target'],'provision:Constitution:21')
        self.assertFalse(any('private' in n['id'] for n in graph['nodes']))
    def test_bare_section_is_not_guessed(self):
        from backend.cloud_research_graph import public_graph
        graph=public_graph([{'source_kind':'public_law','source_url':'https://example.gov.in/test','source_id':'x','chunk_no':1,'content':'Section 35 is mentioned.'}])
        self.assertEqual(graph['edges'],[])
