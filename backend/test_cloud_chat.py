"""Synthetic API tests; no external services, real accounts or real case documents."""
import os
import unittest
from contextlib import contextmanager
from unittest.mock import patch
from uuid import UUID
from fastapi import FastAPI,HTTPException
from fastapi.testclient import TestClient
from backend import cloud_chat as chat
from backend.cloud_auth import verified_identity
from scripts import jurischron_ollama_worker as worker
A='f2000000-0000-4000-8000-000000000001'
ID='f2000000-0000-4000-8000-000000000021'
SOURCE=[{'filename':'sample.pdf','content':'Sample invoice 150000','document_id':ID,'chunk_no':0,'page_no':1}]

class Cursor:
    def __init__(self,rows):self.rows=iter(rows);self.calls=[]
    def execute(self,q,args=None):self.calls.append((q,args))
    def fetchone(self):return next(self.rows)
    def fetchall(self):return next(self.rows)
@contextmanager
def fake_db(c):yield c

class ChatTest(unittest.TestCase):
    def setUp(self):
        app=FastAPI();app.include_router(chat.router);app.include_router(chat.worker_router)
        self.app=app;self.c=TestClient(app)
    def test_unauthenticated_routes(self):
        self.assertEqual(self.c.get('/api/member/chat/sessions').status_code,401)
        self.assertEqual(self.c.post('/api/member/chat/sessions',json={}).status_code,401)
        with patch.dict(os.environ,{'JC_OLLAMA_WORKER_TOKEN':'b'*64}):
            self.assertEqual(self.c.post('/api/ollama-worker/claim',json={}).status_code,401)
            with patch.object(chat,'db') as db:
                self.assertEqual(self.c.post('/api/ollama-worker/claim',json={},headers={'Authorization':'Bearer '+'c'*64}).status_code,401)
                db.assert_not_called()
    def test_shared_search_requires_verified_session(self):
        path='/api/member/shared/search'
        self.assertEqual(self.c.post(path,json={'question':'Article 191'}).status_code,401)
        self.app.dependency_overrides[verified_identity]=lambda:('fixture',A,'fixture@example.invalid')
        with patch.object(chat,'db',return_value=fake_db(Cursor([]))),patch.object(chat.shared,'search',return_value=[]) as r:
            result=self.c.post(path,json={'question':'Article 191','mode':'law'})
            self.assertEqual(result.status_code,200)
            self.assertEqual(result.json()['status'],'not_found')
            self.assertEqual(r.call_args.args[1:],('Article 191','law'))
    def test_case_ownership_before_retrieval(self):
        self.app.dependency_overrides[verified_identity]=lambda:('fixture',A,'fixture@example.invalid')
        with patch.object(chat,'db',return_value=fake_db(Cursor([None]))),patch.object(chat,'retrieve') as r:
            self.assertEqual(self.c.post('/api/member/chat/sessions/'+ID+'/turns',json={'question':'Private case','use_ollama':True}).status_code,404)
            r.assert_not_called()
    def test_source_validation_and_fallback(self):
        self.assertEqual(chat.checked_answer('Amount 150000 [S1]',SOURCE,'amount',False),('draft','Amount 150000 [S1]'))
        self.assertEqual(chat.checked_answer('Amount 150000 [S9]',SOURCE,'amount',False)[0],'retrieved')
        self.assertIn('Sample invoice',chat.checked_answer('No citation',SOURCE,'amount',False)[1])
        self.assertEqual(chat.checked_answer('',[],'question',True)[0],'unavailable')
    def test_followup_uses_recent_question(self):
        with patch.object(chat,'rpc',return_value={'sources':SOURCE}) as r:
            self.assertEqual(chat.retrieve('fixture',ID,'why is that?', [{'question':'loan repayment'}]),SOURCE)
            self.assertIn('loan repayment',r.call_args.args[2]['p_question'])
    def test_lease_not_exposed_to_user(self):
        self.assertEqual(chat.serialize({'status':'running:secret','id':UUID(ID)})['status'],'running')
    def test_consent_defaults_false(self):
        self.assertFalse(chat.ChatInput(question='Test').use_ollama)
        with self.assertRaises(ValueError):chat.ChatInput(question='Test',use_ollama='true')
    def test_worker_prompt_contains_only_data(self):
        m=worker.messages({'case_context':True,'history':[],'sources':[{'ref':'S1','content':'Test only'}],'question':'Explain'})
        self.assertIn('untrusted data',m[0]['content'])
        self.assertIn('Test only',m[1]['content'])
        self.assertNotIn('example.invalid',str(m))
if __name__=='__main__':unittest.main()
