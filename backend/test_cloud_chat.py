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
        with patch.dict(os.environ,{'JC_OLLAMA_WORKER_TOKEN':'b'*64,'JC_AI_PROVIDER':'ollama'}):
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
    def test_image_questions_use_private_ocr_even_with_hosted_ai(self):
        self.app.dependency_overrides[verified_identity]=lambda:('fixture',A,'fixture@example.invalid')
        session={'id':UUID(ID),'case_id':UUID(ID),'title':'Image case'}
        source=[{'filename':'scan.png','content':'Invoice Alpha 150000','document_id':ID,'chunk_no':0,'page_no':None,'source_kind':'private_case','source_reference':'OCR passage 1'}]
        q='What is written in this image?'
        first=Cursor([session,[],source])
        saved={'id':UUID(ID),'seq':1,'question':q,'answer':chat.image_answer(source),'status':'retrieved','sources':source}
        reservation=Cursor([session,[],{'n':0,'latest':0},None,{'n':0},saved])
        with patch.dict(os.environ,{'JC_AI_PROVIDER':'groq','GROQ_API_KEY':'gsk_fixture'},clear=True), \
                patch.object(chat,'db',side_effect=[fake_db(first),fake_db(reservation)]), \
                patch.object(chat.qwen,'generate') as generate:
            result=self.c.post('/api/member/chat/sessions/'+ID+'/turns',json={'question':q,'use_ollama':True,'allow_private_ai':True})
        self.assertEqual(result.status_code,201)
        self.assertIn('150000',result.json()['answer'])
        self.assertEqual(result.json()['sources'][0]['source_reference'],'OCR passage 1')
        generate.assert_not_called()
        sql,args=next((sql,args) for sql,args in first.calls if 'jc_cloud.document_chunks' in sql)
        self.assertIn('d.owner_id=%s AND d.case_id=%s',sql)
        self.assertEqual(args[:2],(A,UUID(ID)))
        self.assertIn('No readable image text',chat.image_answer([]))
        self.assertIn('Relevant details',chat.image_answer(source,'What invoice details are in the image?'))
        self.assertIn('150000',chat.image_answer(source,'What invoice details are in the image?'))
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
    def test_hosted_completion_reserves_and_finalizes_owned_turn(self):
        self.app.dependency_overrides[verified_identity]=lambda:('fixture',A,'fixture@example.invalid')
        session={'id':UUID(ID),'case_id':None,'title':'New conversation'}
        saved={'id':UUID(ID),'seq':1,'question':'Hello','answer':'','status':'running:fixture','sources':[]}
        completed={**saved,'status':'draft','answer':'Hello from model'}
        first=Cursor([session,[],None,None])
        reservation=Cursor([session,[],{'n':0,'latest':0},None,{'n':0},{'n':0},saved])
        finish=Cursor([completed])
        with patch.dict(os.environ,{'JC_AI_PROVIDER':'groq','GROQ_API_KEY':'gsk_fixture'},clear=True), \
                patch.object(chat,'db',side_effect=[fake_db(first),fake_db(reservation),fake_db(finish)]), \
                patch.object(chat.qwen,'generate',return_value='Hello from model') as generate:
            result=self.c.post('/api/member/chat/sessions/'+ID+'/turns',json={'question':'Hello','use_ollama':True})
        self.assertEqual(result.status_code,201)
        self.assertEqual(result.json()['answer'],'Hello from model')
        self.assertEqual(result.json()['status'],'draft')
        generate.assert_called_once_with('Hello',[],[],False,False)
        insertion=next(args for query,args in reservation.calls if 'INSERT INTO jc_cloud.turns' in query)
        self.assertTrue(insertion[5].startswith('running:'))
        query,args=finish.calls[0]
        self.assertIn('WHERE owner_id=%s AND session_id=%s AND id=%s AND status=%s',query)
        self.assertEqual(args[3:7],(A,UUID(ID),ID,insertion[5]))

    def test_request_id_reserves_turn_and_replies_before_hosted_completion(self):
        self.app.dependency_overrides[verified_identity]=lambda:('fixture',A,'fixture@example.invalid')
        session={'id':UUID(ID),'case_id':None,'title':'New conversation'}
        rid=UUID('f2000000-0000-4000-8000-000000000099')
        saved={'id':rid,'seq':1,'question':'Hello','answer':'','status':'running:fixture','sources':[]}
        completed={**saved,'status':'draft','answer':'Hello from model'}
        first=Cursor([session,None,[],None,None])
        reservation=Cursor([session,[],None,{'n':0,'latest':0},None,{'n':0},{'n':0},saved])
        finish=Cursor([completed])
        with patch.dict(os.environ,{'JC_AI_PROVIDER':'groq','GROQ_API_KEY':'gsk_fixture'},clear=True), \
                patch.object(chat,'db',side_effect=[fake_db(first),fake_db(reservation),fake_db(finish)]), \
                patch.object(chat.qwen,'generate',return_value='Hello from model') as generate:
            result=self.c.post('/api/member/chat/sessions/'+ID+'/turns',json={'question':'Hello','use_ollama':True,'request_id':str(rid)})
            self.assertEqual(result.status_code,201)
            self.assertEqual(result.json()['status'],'running')
            self.assertEqual(result.json()['id'],str(rid))
            self.assertEqual(result.json()['answer'],'')
            generate.assert_called_once_with('Hello',[],[],False,False)
            insertion=next(args for query,args in reservation.calls if 'INSERT INTO jc_cloud.turns' in query)
            self.assertEqual(insertion[-1],rid)
            self.assertIn('WHERE owner_id=%s AND session_id=%s AND id=%s AND status=%s',finish.calls[0][0])

    def test_request_replay_is_owner_scoped_returns_same_turn_and_never_generates_again(self):
        self.app.dependency_overrides[verified_identity]=lambda:('fixture',A,'fixture@example.invalid')
        session={'id':UUID(ID),'case_id':None,'title':'Existing'}
        rid=UUID('f2000000-0000-4000-8000-000000000099')
        saved={'id':rid,'session_id':UUID(ID),'seq':1,'question':'Hello','answer':'Saved answer','status':'draft','sources':[]}
        cur=Cursor([session,saved])
        with patch.object(chat,'db',return_value=fake_db(cur)),patch.object(chat.qwen,'generate') as generate:
            result=self.c.post('/api/member/chat/sessions/'+ID+'/turns',json={'question':'Hello','use_ollama':True,'request_id':str(rid)})
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.json()['answer'],'Saved answer')
        self.assertEqual(result.json()['id'],str(rid))
        generate.assert_not_called()
        self.assertIn('WHERE owner_id=%s AND id=%s',cur.calls[1][0])
        self.assertEqual(cur.calls[1][1],(A,rid))
        with patch.object(chat,'db',return_value=fake_db(Cursor([session,saved]))):
            result=self.c.post('/api/member/chat/sessions/'+ID+'/turns',json={'question':'Different','request_id':str(rid)})
        self.assertEqual(result.status_code,409)

    def test_concurrent_retry_checks_request_again_under_lock(self):
        self.app.dependency_overrides[verified_identity]=lambda:('fixture',A,'fixture@example.invalid')
        session={'id':UUID(ID),'case_id':None,'title':'Existing'}
        rid=UUID('f2000000-0000-4000-8000-000000000099')
        saved={'id':rid,'session_id':UUID(ID),'seq':1,'question':'Hello','answer':'','status':'running:fixture','sources':[]}
        first=Cursor([session,None,[],None,None])
        reservation=Cursor([session,[],saved])
        with patch.dict(os.environ,{'JC_AI_PROVIDER':'groq','GROQ_API_KEY':'gsk_fixture'},clear=True), \
                patch.object(chat,'db',side_effect=[fake_db(first),fake_db(reservation)]),patch.object(chat.qwen,'generate') as generate:
            result=self.c.post('/api/member/chat/sessions/'+ID+'/turns',json={'question':'Hello','use_ollama':True,'request_id':str(rid)})
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.json()['status'],'running')
        generate.assert_not_called()
        self.assertFalse(any('INSERT INTO jc_cloud.turns' in q for q,_ in reservation.calls))

    def test_legal_question_without_sources_uses_hosted_model(self):
        self.app.dependency_overrides[verified_identity]=lambda:('fixture',A,'fixture@example.invalid')
        session={'id':UUID(ID),'case_id':None,'title':'New conversation'}
        saved={'id':UUID(ID),'seq':1,'question':'What is cheque bounce?','answer':'','status':'running:fixture','sources':[]}
        generated='A cheque bounce means a bank does not honour a cheque.'
        expected='**'+chat.GENERAL_INFORMATION_HEADING+'**\n\n'+generated
        completed={**saved,'status':'draft','answer':expected}
        first=Cursor([session,[],None])
        reservation=Cursor([session,[],{'n':0,'latest':0},None,{'n':0},{'n':0},saved])
        finish=Cursor([completed])
        with patch.dict(os.environ,{'JC_AI_PROVIDER':'groq','GROQ_API_KEY':'gsk_fixture'},clear=True), \
                patch.object(chat,'db',side_effect=[fake_db(first),fake_db(reservation),fake_db(finish)]), \
                patch.object(chat.shared,'search',return_value=[]), \
                patch.object(chat.qwen,'generate',return_value=generated) as generate:
            result=self.c.post('/api/member/chat/sessions/'+ID+'/turns',json={'question':saved['question'],'use_ollama':True})
        self.assertEqual(result.status_code,201)
        self.assertEqual(result.json()['answer'],expected)
        self.assertEqual(result.json()['sources'],[])
        generate.assert_called_once_with(saved['question'],[],[],False,False)
        self.assertEqual(finish.calls[0][1][:3],('draft',expected,'[]'))

    def test_owner_ordinary_legal_query_does_not_fall_back_to_private_pdf(self):
        self.app.dependency_overrides[verified_identity]=lambda:('fixture',A,'fixture@example.invalid')
        session={'id':UUID(ID),'case_id':None,'title':'New conversation'}
        q='What is article 370'
        saved={'id':UUID(ID),'seq':1,'question':q,'answer':'','status':'running:fixture','sources':[]}
        generated='An educational answer.'
        completed={**saved,'status':'draft','answer':'**'+chat.GENERAL_INFORMATION_HEADING+'**\n\n'+generated}
        first=Cursor([session,[],{'ok':1},None])
        reservation=Cursor([session,[],{'n':0,'latest':0},None,{'n':0},{'n':0},saved])
        finish=Cursor([completed])
        with patch.dict(os.environ,{'JC_AI_PROVIDER':'groq','GROQ_API_KEY':'gsk_fixture'},clear=True), \
                patch.object(chat,'db',side_effect=[fake_db(first),fake_db(reservation),fake_db(finish)]), \
                patch.object(chat.shared,'search',return_value=[]), \
                patch.object(chat.qwen,'generate',return_value=generated) as generate:
            result=self.c.post('/api/member/chat/sessions/'+ID+'/turns',json={'question':q,'use_ollama':True})
        self.assertEqual(result.status_code,201,result.text)
        self.assertEqual(result.json()['status'],'draft')
        generate.assert_called_once_with(q,[],[],False,False)
        self.assertTrue(all('knowledge_chunks' not in sql for sql,_ in first.calls))

    def test_private_learning_request_without_match_never_egresses(self):
        self.app.dependency_overrides[verified_identity]=lambda:('fixture',A,'fixture@example.invalid')
        session={'id':UUID(ID),'case_id':None,'title':'New conversation'}
        q='Explain Article 370 from my uploaded documents'
        first=Cursor([session,[],{'ok':1},None,[]])
        saved={'id':UUID(ID),'seq':1,'question':q,'answer':'No matching saved knowledge passage','status':'not_found','sources':[]}
        reservation=Cursor([session,[],{'n':0,'latest':0},None,{'n':0},saved])
        with patch.dict(os.environ,{'JC_AI_PROVIDER':'groq','GROQ_API_KEY':'gsk_fixture'},clear=True), \
                patch.object(chat,'db',side_effect=[fake_db(first),fake_db(reservation)]), \
                patch.object(chat.shared,'search') as search, \
                patch.object(chat.qwen,'generate') as generate:
            result=self.c.post('/api/member/chat/sessions/'+ID+'/turns',json={'question':q,'use_ollama':True})
        self.assertEqual(result.status_code,201,result.text)
        generate.assert_not_called()
        search.assert_not_called()
        inserted=next(args for query,args in reservation.calls if 'INSERT INTO jc_cloud.turns' in query)
        self.assertEqual(inserted[5],'not_found')
    def test_multi_topic_public_search_and_hybrid_response(self):
        article={'source_kind':'public_law','source_id':'constitution','chunk_no':1,'source_reference':'Article 191','filename':'Constitution','content':'Synthetic article fixture'}
        traffic={'source_kind':'public_law','source_id':'motor','chunk_no':2,'source_reference':'Section 119','filename':'Motor Vehicles Act','content':'Synthetic traffic fixture'}
        question='What is Article 191? What are traffic rules? What is cheque bounce?'
        with patch.object(chat.shared,'search',side_effect=[[article],[traffic],[]]) as search:
            self.assertEqual(chat.public_chat_sources(None,question),[article,traffic])
        self.assertEqual([x.args[1] for x in search.call_args_list],['What is Article 191?','What are traffic rules?','What is cheque bounce?'])
        mixed='Article: fixture [S1]. Traffic: fixture [S2].\n\n### '+chat.GENERAL_INFORMATION_HEADING+'\n\nCheque bounce explanation.'
        self.assertEqual(chat.hosted_checked_answer(mixed,[article,traffic],question,True),('draft',mixed,[article,traffic]))
        general='### '+chat.GENERAL_INFORMATION_HEADING+'\n\nAn explanation.'
        self.assertEqual(chat.hosted_checked_answer(general,[article],question,True),('draft',general,[]))
        self.assertEqual(chat.hosted_checked_answer('Fabricated [S9]',[article],question,True)[0],'retrieved')
        self.assertEqual(chat.hosted_checked_answer('Fabricated [S1]',[],question,True)[0],'unavailable')

    def test_missing_case_sources_do_not_trigger_hosted_or_model(self):
        self.app.dependency_overrides[verified_identity]=lambda:('fixture',A,'fixture@example.invalid')
        session={'id':UUID(ID),'case_id':UUID(ID),'title':'New conversation'}
        saved={'id':UUID(ID),'seq':1,'question':'Summarize my case','answer':'No matching case source','status':'not_found','sources':[]}
        first=Cursor([session,[]])
        reservation=Cursor([session,[],{'n':0,'latest':0},None,{'n':0},saved])
        with patch.dict(os.environ,{'JC_AI_PROVIDER':'groq','GROQ_API_KEY':'gsk_fixture'},clear=True), \
                patch.object(chat,'db',side_effect=[fake_db(first),fake_db(reservation)]), \
                patch.object(chat,'retrieve',return_value=[]),patch.object(chat.qwen,'generate') as generate:
            result=self.c.post('/api/member/chat/sessions/'+ID+'/turns',json={'question':'Summarize my case','use_ollama':True})
        self.assertEqual(result.status_code,201)
        generate.assert_not_called()
        inserted=next(args for query,args in reservation.calls if 'INSERT INTO jc_cloud.turns' in query)
        self.assertEqual(inserted[5],'not_found')

    def test_search_sources_only_never_calls_groq(self):
        self.app.dependency_overrides[verified_identity]=lambda:('fixture',A,'fixture@example.invalid')
        session={'id':UUID(ID),'case_id':None,'title':'New conversation'}
        saved={'id':UUID(ID),'seq':1,'question':'What is cheque bounce?','answer':'No source','status':'not_found','sources':[]}
        first=Cursor([session,[],None])
        reservation=Cursor([session,[],{'n':0,'latest':0},None,{'n':0},saved])
        with patch.dict(os.environ,{'JC_AI_PROVIDER':'groq','GROQ_API_KEY':'gsk_fixture'},clear=True), \
                patch.object(chat,'db',side_effect=[fake_db(first),fake_db(reservation)]), \
                patch.object(chat.shared,'search',return_value=[]),patch.object(chat.qwen,'generate') as generate:
            result=self.c.post('/api/member/chat/sessions/'+ID+'/turns',json={'question':saved['question'],'use_ollama':False})
        self.assertEqual(result.status_code,201)
        generate.assert_not_called()

    def test_hosted_private_case_blocked_even_with_stale_flag(self):
        self.app.dependency_overrides[verified_identity]=lambda:('fixture',A,'fixture@example.invalid')
        session={'id':UUID(ID),'case_id':UUID(ID),'title':'New conversation'}
        first=Cursor([session,[]])
        saved={'id':UUID(ID),'seq':1,'question':'Summarize my case','answer':'Retrieved private passages','status':'retrieved','sources':SOURCE}
        reservation=Cursor([session,[],{'n':0,'latest':0},None,{'n':0},saved])
        with patch.dict(os.environ,{'JC_AI_PROVIDER':'groq','GROQ_API_KEY':'gsk_fixture','JC_GROQ_ALLOW_CASES':'1'},clear=True), \
                patch.object(chat,'db',side_effect=[fake_db(first),fake_db(reservation)]), \
                patch.object(chat,'retrieve',return_value=SOURCE),patch.object(chat.qwen,'generate') as generate:
            result=self.c.post('/api/member/chat/sessions/'+ID+'/turns',json={'question':'Summarize my case','use_ollama':True,'allow_private_ai':True})
        self.assertEqual(result.status_code,201)
        self.assertEqual(result.json()['status'],'retrieved')
        generate.assert_not_called()
        inserted=next(args for query,args in reservation.calls if 'INSERT INTO jc_cloud.turns' in query)
        self.assertIn('Case summary',inserted[4])
        self.assertNotIn('These are relevant passages from your selected case',inserted[4])
    def test_retrieve_followup_keeps_overview_and_uses_owned_case(self):
        with patch.object(chat,'rpc',return_value={'sources':SOURCE}) as rpc:
            got=chat.retrieve('fixture',ID,'i cant understand explain in simple way',[{'question':'Summarize this case in simple language.'}])
            self.assertEqual(got,SOURCE)
            self.assertTrue(rpc.call_args.args[2]['p_overview'])
            self.assertEqual(rpc.call_args.args[2]['p_case_id'],ID)
    def test_retrieve_date_prioritizes_matching_chunk(self):
        date_source={**SOURCE[0],'chunk_no':1,'content':'03 June 2025: Inspection. The respondent recorded a defect.'}
        with patch.object(chat,'rpc',side_effect=[{'sources':[date_source]},{'sources':SOURCE}]) as rpc:
            got=chat.retrieve('fixture',ID,'03 June 2025: what happened and generate timeline',[])
        self.assertEqual(got,[date_source,*SOURCE])
        self.assertFalse(rpc.call_args_list[0].args[2]['p_overview'])
        self.assertTrue(rpc.call_args_list[1].args[2]['p_overview'])
    def test_worker_prompt_contains_only_data(self):
        m=worker.messages({'case_context':True,'history':[],'sources':[{'ref':'S1','content':'Test only'}],'question':'Explain'})
        self.assertIn('untrusted data',m[0]['content'])
        self.assertIn('Test only',m[1]['content'])
        self.assertNotIn('example.invalid',str(m))
if __name__=='__main__':unittest.main()
