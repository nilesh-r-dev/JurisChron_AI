"""Synthetic regression evaluation: retrieval, private scope, summary and PDF."""
import io
import json
import re
import unittest
from unittest.mock import patch
from pypdf import PdfReader
from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend import cloud_quality as quality,cloud_case_summary as cs,cloud_original as original,cloud_qwen as qwen,cloud_chat as chat,cloud_shared as shared,cloud_knowledge as knowledge
from backend.cloud_auth import verified_identity
from backend.test_cloud_chat import Cursor, fake_db, A, ID

def row(n,content,doc='a',page=1):
    return {'document_id':doc,'filename':doc+'.pdf','chunk_no':n,'page_no':page,'source_kind':'private_case','content':content}

ROWS=[
    row(0,'Petitioner: Example Alpha\nRespondent: Example Beta\nSubject: dispute regarding a loan.'),
    row(1,'The petitioner claims that INR 150,000 was transferred as a loan on 10 January 2024. The respondent denies a loan and describes shared expenses.'),
    row(2,'10 March 2024: The petitioner says repayment was due.\n18 March 2024: The petitioner says a written request was sent.'),
    row(3,'The respondent disputes the alleged repayment terms. A written reply was filed on 15 May 2024.',doc='b'),
    row(4,'12 June 2024: The court reviewed documents. The next hearing was listed for 05 July 2024.',doc='c'),
    row(5,'The case remains pending. No final judgment is recorded.',doc='c'),
]
class QualityTest(unittest.TestCase):
    def test_exact_date_at_end_of_large_case(self):
        distractors=[row(i,'March 2024 invoice description, administrative correspondence.',doc='noise') for i in range(200)]
        got=quality.select_sources(distractors+ROWS,'What happened on 10 March 2024?')
        self.assertEqual(got,[ROWS[2]])
        self.assertIn('repayment was due',cs.summarize('What happened on 10 March 2024?',got))
        self.assertIn('10 March 2024',cs.summarize('Explain in detail',got,'What happened on 10 March 2024?'))
        self.assertEqual(quality.select_sources(ROWS,'What happened 11 March 2024?'),[])
    def test_rank_exact_terms_and_no_match(self):
        noise=[row(i,'Repayment discussions are not specified.',doc='noise') for i in range(15)]
        got=quality.select_sources(noise+ROWS,'What are disputed repayment terms?')
        self.assertEqual(got[0],ROWS[3])
        self.assertEqual(quality.select_sources(ROWS,'Quantum chromodynamics'),[])
    def test_broad_covers_late_status_financial_and_conflict(self):
        many=[row(i,'Unrelated invoice administrative record.',doc='noise') for i in range(100)]
        got=quality.select_sources(many+ROWS,'Summarize my case')
        self.assertTrue(any('No final judgment' in x['content'] for x in got))
        self.assertTrue(any('denies a loan' in x['content'] for x in got))
        self.assertTrue(any('next hearing' in x['content'] for x in got))
        answer=cs.summarize('Summarize my case',got)
        for snippet in ('Case summary','Disputed or competing accounts','Amounts and financial records','Current position','150,000','denies a loan','No final judgment'):
            self.assertIn(snippet,answer)
        self.assertTrue(all(1<=int(n)<=len(got) for n in re.findall(r'\[S(\d+)\]',answer)))
    def test_query_has_owner_case_deletion_guard(self):
        c=Cursor([{'ok':1},ROWS])
        sources=quality.owned_case_records(c,A,ID)
        self.assertEqual(len(sources),len(ROWS))
        self.assertEqual(c.calls[0][1],(A,ID))
        sql,args=c.calls[1]
        self.assertIn('d.owner_id=%s AND d.case_id=%s AND NOT d.deletion_pending',sql)
        self.assertIn('p.owner_id=d.owner_id AND p.document_id=d.id',sql)
        self.assertEqual(args,(A,ID,quality.MAX_ROWS))
    def test_document_inventory_and_report_pdf(self):
        inventory=[{'filename':x,'index_status':'ready','chunks':2} for x in ('a.pdf','b.pdf','c.pdf')]
        inventory.append({'filename':'missing.pdf','index_status':'pending','chunks':0})
        pdf=original.report_bytes('Example <case> & brief',ROWS,inventory)
        reader=PdfReader(io.BytesIO(pdf))
        text='\n'.join(page.extract_text() for page in reader.pages)
        for snippet in ('JurisChron AI','Professional case brief','Executive summary','Chronology of dated records','Source references','missing.pdf','Example <case> & brief','150,000','No final judgment','[S'):
            self.assertIn(snippet,text)
        self.assertNotIn('Evidence appendix',text)
        self.assertGreaterEqual(len(reader.pages),1)
        for n,page in enumerate(reader.pages,1):
            self.assertIn('Page '+str(n),page.extract_text())
    def test_long_report_and_unicode_are_explicit(self):
        rows=[row(i,('Repetitive but individually numbered record %d. ' % i)*25+' देव नागरी',doc='b'+str(i)) for i in range(25)]
        pdf=original.report_bytes('Report',rows,mode='evidence')
        reader=PdfReader(io.BytesIO(pdf))
        txt='\n'.join(p.extract_text() for p in reader.pages)
        self.assertIn('[text not renderable]',txt)
        self.assertIn('Some characters or scripts cannot be rendered',txt)
        self.assertGreater(len(reader.pages),4)
    def test_report_and_search_require_authentication(self):
        from backend.cloud_retrieval import router as retrieval
        app=FastAPI();app.include_router(original.router);app.include_router(retrieval)
        client=TestClient(app)
        self.assertEqual(client.get('/api/member/workspace/cases/'+ID+'/report').status_code,401)
        self.assertEqual(client.post('/api/member/cases/'+ID+'/search',json={'question':'payment'}).status_code,401)
    def test_public_multi_reference_query(self):
        with patch.object(chat.shared,'search',return_value=[]) as search:
            chat.public_chat_sources(None,'Compare Article 21 and Article 191')
        self.assertEqual([shared.exact_ref(x.args[1]) for x in search.call_args_list],[('Constitution','21'),('Constitution','191')])
    def test_public_rerank_prefers_sentence_level_support(self):
        base={'source_id':'one','filename':'Fixture','source_url':'https://example.gov.in/a.pdf','source_type':'judgment','source_reference':'PDF page 1'}
        sparse={**base,'chunk_no':0,'content':'Contract background. Numerous other topics. Damages were discussed.'}
        direct={**base,'source_id':'two','chunk_no':1,'content':'Contract damages are discussed together in this synthetic evidence.'}
        c=Cursor([[sparse,direct]])
        self.assertEqual(shared.search(c,'contract damages','judgment')[0]['source_id'],'two')
    def test_learning_query_is_scoped_and_concept_exact(self):
        lesson={'id':ID,'status':'draft','studio_metadata':{'question':'What is a lattice?','answer':'A lattice is an ordered structure.'}}
        c=Cursor([{'ok':1},lesson])
        result=knowledge.lookup(c,A,'Define lattice')
        self.assertEqual(result['answer'],lesson['studio_metadata']['answer'])
        sql,args=c.calls[1]
        self.assertIn('s.created_by=n.uid',sql)
        self.assertIn('=n.concept',sql)
        self.assertEqual(args,(A,'define lattice'))
    def test_prompt_for_structured_quality_and_privacy(self):
        pub={'source_kind':'public_law','filename':'Fixture Act','content':'Public passage','source_reference':'Section 1'}
        msgs=qwen.make_messages('Explain in detail',[pub],[],False,False)
        self.assertIn("actual holding",msgs[0]['content'])
        self.assertIn('each citation actually supports',msgs[0]['content'])
        self.assertNotIn('private_case',msgs[1]['content'])
        with self.assertRaises(qwen.HostedError):
            qwen.make_messages('Explain in detail',ROWS,[],False,False)
if __name__=='__main__':unittest.main()
