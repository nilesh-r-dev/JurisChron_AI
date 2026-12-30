"""Regression coverage for contextual legal questions without external models."""
import json
import os
import unittest
from unittest.mock import patch
from uuid import UUID
from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend import cloud_case_law as law, cloud_chat as chat
from backend.cloud_auth import verified_identity
from backend.test_cloud_chat import Cursor, fake_db, A, ID

def record(content,chunk=0):
    return {'source_kind':'private_case','filename':'reference.pdf','document_id':ID,
            'page_no':chunk+1,'chunk_no':chunk,'source_reference':f'Passage {chunk+1}',
            'content':content,'window_start':1}

GUIDE=[
    record('INDIAN LAW GUIDE\nThis guide is a structured reference to major central laws and constitutional provisions.'),
    record('Contents\n 1. Constitutional framework of India\n 2. Criminal law and procedure\n 3. Evidence law\n 4. Contract, property and commercial law\n 5. Family law\n 6. Technology and data regulation',1),
    record('The Constitution of India contains Article 21. This is educational material.',2)
]

class LawTest(unittest.TestCase):
    def test_intent(self):
        for q in ('What is law in that','What laws are covered in this document?',
                  'Which law applies to my case?', 'What are the relevant legal provisions?',
                  'Which sections are mentioned in this PDF?', 'Explain the law in that.'):
            with self.subTest(q=q):
                self.assertTrue(law.requested(q))
                self.assertTrue(chat.use_case_context(q,ID))
        for q in ('What is law?', 'What is IPC Section 202?', 'Explain Article 191',
                  'Summarize this case', 'What happened on 10 March 2024?',
                  'What is Article 21 in this document?'):
            with self.subTest(q=q):self.assertFalse(law.requested(q))
        self.assertFalse(chat.use_case_context('What is law in that',None))

    def test_guide_overview(self):
        answer,sources=law.answer(GUIDE)
        self.assertIn('Laws covered in this document',answer)
        self.assertIn('Constitutional framework of India',answer)
        self.assertIn('Contract, property and commercial law',answer)
        self.assertIn('not one particular Act',answer)
        self.assertEqual(sources,GUIDE[:2])
        self.assertIn('[S1]',answer); self.assertIn('[S2]',answer)

    def test_judgment_does_not_infer_applicability(self):
        row=record('The appellant relied on Article 21 of the Constitution of India. The court referred to Section 112 of the Indian Evidence Act in another judgment.')
        answer,sources=law.answer([row])
        self.assertIn('Article 21',answer)
        self.assertIn('Section 112',answer)
        self.assertIn('does not establish that a provision governs',answer)
        self.assertIn('another judgment',answer)
        self.assertEqual(sources,[row])

    def test_no_named_law_reports_issue_without_inventing_statute(self):
        row=record('The dispute concerns the delivery of a machine and unpaid invoices.')
        answer,sources=law.answer([row])
        self.assertIn('delivery of a machine',answer)
        self.assertIn('could not identify a specific named law',answer)
        self.assertNotIn('Contract Act',answer)
        self.assertEqual(sources,[row])

    def test_empty_and_foreign_source_excluded(self):
        for rows in ([],[{**GUIDE[0],'source_kind':'public_law'}]):
            answer,sources=law.answer(rows)
            self.assertIn('No indexed text',answer)
            self.assertEqual(sources,[])

    def test_private_case_chat_uses_guide_and_never_calls_provider(self):
        app=FastAPI(); app.include_router(chat.router)
        app.dependency_overrides[verified_identity]=lambda:('fixture',A,'fixture@example.invalid')
        c=TestClient(app); q='What is law in that'
        sess={'id':UUID(ID),'case_id':UUID(ID),'title':'New conversation'}
        rows=[{k:v for k,v in r.items() if k not in ('source_kind','source_reference')} for r in GUIDE]
        first=Cursor([sess,[],{'ok':1},rows])
        reservation=Cursor([sess,[],{'n':0,'latest':0},None,{'n':0},
                            {'id':UUID(ID),'seq':1,'question':q,'answer':'saved','status':'retrieved','sources':[]}])
        with patch.dict(os.environ,{'JC_AI_PROVIDER':'groq','GROQ_API_KEY':'gsk_fixture'},clear=True), \
             patch.object(chat,'db',side_effect=[fake_db(first),fake_db(reservation)]), \
             patch.object(chat.qwen,'generate') as generate, \
             patch.object(chat,'public_chat_sources') as public, \
             patch.object(chat.knowledge,'lookup') as learn:
            resp=c.post('/api/member/chat/sessions/'+ID+'/turns',json={'question':q,'use_ollama':True,'allow_private_ai':True})
        self.assertEqual(resp.status_code,201)
        generate.assert_not_called(); public.assert_not_called();learn.assert_not_called()
        sql,args=next((sql,args) for sql,args in first.calls if 'document_chunks' in sql)
        self.assertIn('d.owner_id=%s AND d.case_id=%s',sql)
        self.assertEqual(args[:2],(A,UUID(ID)))
        insert=next(args for sql,args in reservation.calls if 'INSERT INTO jc_cloud.turns' in sql)
        self.assertIn('Laws covered in this document',insert[4])
        self.assertEqual(insert[5],'retrieved')
        self.assertEqual(len(json.loads(insert[6])),2)

    def test_general_ambiguous_reference_asks_for_context(self):
        app=FastAPI();app.include_router(chat.router)
        app.dependency_overrides[verified_identity]=lambda:('fixture',A,'fixture@example.invalid')
        c=TestClient(app);q='What is law in that'
        sess={'id':UUID(ID),'case_id':None,'title':'New conversation'}
        first=Cursor([sess,[]])
        reservation=Cursor([sess,[],{'n':0,'latest':0},None,{'n':0},
                            {'id':UUID(ID),'seq':1,'question':q,'answer':'saved','status':'not_found','sources':[]}])
        with patch.dict(os.environ,{'JC_AI_PROVIDER':'groq','GROQ_API_KEY':'gsk_fixture'},clear=True), \
             patch.object(chat,'db',side_effect=[fake_db(first),fake_db(reservation)]), \
             patch.object(chat.qwen,'generate') as generate, \
             patch.object(chat,'public_chat_sources') as public:
            resp=c.post('/api/member/chat/sessions/'+ID+'/turns',json={'question':q,'use_ollama':True})
        self.assertEqual(resp.status_code,201)
        generate.assert_not_called();public.assert_not_called()
        insert=next(args for sql,args in reservation.calls if 'INSERT INTO jc_cloud.turns' in sql)
        self.assertIn('Which case, document or situation',insert[4])

if __name__=='__main__':unittest.main()
