import unittest
from unittest.mock import patch
from backend import cloud_knowledge as k
from backend import cloud_chat as chat
from backend.test_cloud_chat import Cursor, fake_db, A, ID
from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend.cloud_auth import verified_identity
from uuid import UUID

LESSON={'id':ID,'status':'draft','studio_metadata':{'question':'What is a lattice?','answer':'A lattice is an ordered structure.'}}
DOC={'id':ID,'title':'Lattice notes.pdf','status':'draft','chunk_no':2,'locator':'Page 3','text':'A lattice is an ordered structure. In mathematics a lattice has joins and meets.'}
PUB={'source_kind':'public_law','content':'Fixture approved source.'}

class KnowledgeTests(unittest.TestCase):
    def test_nonowner_never_reads_private_rows(self):
        c=Cursor([None])
        self.assertIsNone(k.lookup(c,A,'What is a lattice?'))
        self.assertEqual(len(c.calls),1)
    def test_owner_exact_teaching(self):
        c=Cursor([{'ok':1},LESSON])
        got=k.lookup(c,A,'What is a lattice?')
        self.assertEqual(got['answer'],LESSON['studio_metadata']['answer'])
        self.assertEqual(got['sources'][0]['source_kind'],'private_learning')
        self.assertIn('s.created_by=n.uid',c.calls[1][0])
        self.assertEqual(c.calls[1][1],(A,'what is a lattice'))
    def test_owner_pdf_index_local(self):
        c=Cursor([{'ok':1},None,[DOC]])
        got=k.lookup(c,A,'Explain lattice')
        self.assertIn('joins and meets',got['answer'])
        self.assertIn('[S1]',got['answer'])
        self.assertIn("created_by=%s",c.calls[-1][0])
        self.assertIn("' & '",c.calls[-1][0])
        self.assertIsNone(k.lookup(Cursor([{'ok':1},None,[DOC]]),A,'lattice cryptography'))
    def test_ordinary_legal_query_does_not_lookup_raw_private_document(self):
        c=Cursor([{'ok':1},None])
        self.assertIsNone(k.lookup(c,A,'What is Article 370?',allow_documents=False))
        self.assertEqual(len(c.calls),2)
        self.assertTrue(all('knowledge_chunks' not in sql for sql,_ in c.calls))
        self.assertEqual(k.lookup(Cursor([{'ok':1},LESSON]),A,'What is a lattice?',allow_documents=False)['answer'],LESSON['studio_metadata']['answer'])
    def test_feedback_exact_owner_only_and_latest_negative(self):
        row={'answer':'Fixture answer','rating':'up','status':'draft','sources':[]}
        c=Cursor([row])
        self.assertEqual(k.reusable(c,A,'Define lattice?',[]),'Fixture answer')
        self.assertEqual(c.calls[0][1],(A,'define lattice'))
        self.assertIn('s.case_id IS NULL',c.calls[0][0])
        self.assertIn('f.updated_at DESC',c.calls[0][0])
        self.assertIsNone(k.reusable(Cursor([{**row,'rating':'down'}]),A,'Define lattice',[]))
        self.assertIsNone(k.reusable(Cursor([]),A,'What is the latest news?',[]))
        self.assertIsNone(k.reusable(Cursor([]),A,'Explain in detail',[]))
        self.assertIsNone(k.reusable(Cursor([{**row,'sources':[PUB]}]),A,'Define lattice',[]))
    def test_public_cache_requires_same_approved_evidence(self):
        row={'answer':'Fixture answer [S1]','rating':'up','status':'draft','sources':[PUB]}
        self.assertEqual(k.reusable(Cursor([row]),A,'Section 1',[PUB],True),row['answer'])
        self.assertIsNone(k.reusable(Cursor([row]),A,'Section 1',[{**PUB,'content':'Changed'}],True))
        self.assertIsNone(k.reusable(Cursor([]),A,'Section 1',[],True))
    def route(self,first,question,history=None):
        app=FastAPI();app.include_router(chat.router)
        app.dependency_overrides[verified_identity]=lambda:('fixture',A,'fixture@example.invalid')
        session={'id':UUID(ID),'case_id':None,'title':'New conversation'}
        latest=(history or [{}])[-1].get('seq',0)
        row={'id':UUID(ID),'seq':latest+1,'question':question,'answer':'fixture','status':'retrieved','sources':[]}
        reserve=Cursor([session,[],{'n':latest,'latest':latest},None,{'n':0},row])
        with patch.object(chat,'db',side_effect=[fake_db(first),fake_db(reserve)]),patch.object(chat.qwen,'generate') as model:
            result=TestClient(app).post('/api/member/chat/sessions/'+ID+'/turns',json={'question':question,'use_ollama':True})
        self.assertEqual(result.status_code,201,result.text)
        model.assert_not_called()
        return next(args for sql,args in reserve.calls if 'INSERT INTO jc_cloud.turns' in sql)
    def test_chat_learned_answer_never_calls_groq(self):
        session={'id':UUID(ID),'case_id':None,'title':'New conversation'}
        got=self.route(Cursor([session,[],{'ok':1},LESSON]),'What is a lattice?')
        self.assertEqual(got[4],LESSON['studio_metadata']['answer'])
        self.assertEqual(got[5],'retrieved')
    def test_chat_liked_answer_never_calls_groq(self):
        session={'id':UUID(ID),'case_id':None,'title':'New conversation'}
        got=self.route(Cursor([session,[],None,{'answer':'Fixture answer','rating':'up','status':'draft','sources':[]}]),'Define lattice')
        self.assertEqual(got[4],'Fixture answer')
    def test_followup_to_private_knowledge_never_calls_groq_after_delete(self):
        session={'id':UUID(ID),'case_id':None,'title':'New conversation'}
        history=[{'seq':1,'question':'What is a lattice?','status':'retrieved','sources':[{'source_kind':'private_learning'}]}]
        got=self.route(Cursor([session,history,{'ok':1},None,[]]),'Explain in detail',history)
        self.assertEqual(got[5],'not_found')

if __name__=='__main__':unittest.main()
