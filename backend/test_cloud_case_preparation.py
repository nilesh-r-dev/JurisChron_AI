"""Synthetic case preparation tests; no actual client data or model calls."""
import os
import re
import unittest
from uuid import UUID
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend import cloud_case_preparation as prep, cloud_chat as chat
from backend.cloud_auth import verified_identity
from backend.test_cloud_judgment_digest import fixture,row
from backend.test_cloud_chat import Cursor,fake_db,A,ID

def file(doc,name,chunks=1,status='ready'):
    return dict(document_id=doc,filename=name,index_status=status,chunks=chunks)
def loan():
    return [
        dict(row(1,'The petitioner claims that INR 150000 was transferred as a personal loan. The respondent disputes the loan repayment terms. The petitioner relies on a bank transaction receipt. The respondent denies that the transfer was a loan.','claim'),filename='petition.pdf'),
        dict(row(1,'Bank transaction: INR 150000 transferred to the recipient.','bank'),filename='bank_statement.pdf'),
    ]
class PreparationTest(unittest.TestCase):
    def test_intents_and_roles(self):
        for q in ('what document i need to win this case','where i am weak','where i made mistakes','Analyze my case: strengths, weaknesses and documents needed.','Which documents should I collect?','How to win this case'):
            self.assertTrue(prep.requested(q),q)
        for q in ('can I win a football match','what is Article 191','who is the defendant','summarize this case'):
            self.assertFalse(prep.requested(q),q)
        hist=[{'question':'what document i need to win this case'}]
        self.assertTrue(prep.continued('I am the defendant',hist))
        self.assertEqual(prep.role('I am the defendant',hist),'defendant')
        self.assertFalse(prep.continued('what',hist+[{'question':'What is Article 191?'}]))
    def test_judgment_is_not_a_will_or_a_final_title_decision(self):
        a,s=prep.analyze('what document i need to win this case',fixture(),[file('synthetic','will judgment.pdf',5)])
        for term in ('Example Person','claimed to be the son','defendants denied','Will dated','appeal was allowed','original lawsuit was ordered to continue','Sworn affidavits','Birth, school and domicile','not a final determination','not a finding'):
            self.assertIn(term,a)
        self.assertNotIn('Class 1 legal heir',a)
        self.assertNotIn('prior appeal',a)
        self.assertNotIn('will judgment.pdf (indexed candidate)',next(l for l in a.splitlines() if 'Original or certified will' in l))
        self.assertTrue(all(1<=int(n)<=len(s) for n in re.findall(r'\[S(\d+)\]',a)))
        self.assertLessEqual(len(s),16)
    def test_loan_gaps_and_role_specific_preparation(self):
        a,s=prep.analyze('I am the respondent. Which documents should I collect?',loan(),[file('claim','petition.pdf'),file('bank','bank_statement.pdf'),file('missing','loan_agreement.pdf',0,'pending')])
        self.assertIn('Your stated role:** Respondent',a)
        self.assertIn('alternative purpose, repayments',a)
        self.assertIn(r'bank\_statement.pdf (indexed candidate)',a)
        self.assertIn(r'loan\_agreement.pdf (not fully indexed',a)
        self.assertIn('not automatically proof of a loan',a)
        self.assertTrue(s)
    def test_separate_precedent_not_used_as_own_facts(self):
        a,s=prep.analyze('Analyze my case',loan()+fixture(),[])
        self.assertIn('Separate judgment files were not used as facts about you',a)
        self.assertNotIn('Example Person',a)
        self.assertTrue(all(r['document_id']!='synthetic' for r in s))
    def test_empty_case(self):
        a,s=prep.analyze('what documents do i need?',[],[])
        self.assertIn('No readable case passages',a)
        self.assertFalse(s)
    def test_private_endpoint_never_calls_provider(self):
        app=FastAPI();app.include_router(chat.router)
        app.dependency_overrides[verified_identity]=lambda:('fixture',A,'fixture@example.invalid')
        client=TestClient(app)
        session={'id':UUID(ID),'case_id':UUID(ID),'title':'Loan case'}
        rows=loan();inventory=[file('claim','petition.pdf'),file('bank','bank_statement.pdf')]
        q='what document i need to win this case'
        a,s=prep.analyze(q,rows,inventory)
        first=Cursor([session,[],{'ok':1},rows,inventory])
        saved={'id':UUID(ID),'seq':1,'question':q,'answer':a,'status':'retrieved','sources':s}
        reservation=Cursor([session,[],{'n':0,'latest':0},None,{'n':0},saved])
        with patch.dict(os.environ,{'JC_AI_PROVIDER':'groq','GROQ_API_KEY':'gsk_fixture'},clear=True), patch.object(chat,'db',side_effect=[fake_db(first),fake_db(reservation)]), patch.object(chat.qwen,'generate') as generate, patch.object(chat,'worker_online',return_value=True):
            result=client.post('/api/member/chat/sessions/'+ID+'/turns',json={'question':q,'use_ollama':True,'allow_private_ai':True})
        self.assertEqual(result.status_code,201,result.text)
        generate.assert_not_called()
        sql,args=next((sql,args) for sql,args in first.calls if 'CROSS JOIN LATERAL' in sql)
        self.assertIn('d.owner_id=%s AND d.case_id=%s',sql)
        self.assertEqual(args[:2],(A,UUID(ID)))
        params=next(args for query,args in reservation.calls if 'INSERT INTO jc_cloud.turns' in query)
        self.assertIn('Case preparation and evidence review',str(params))
        self.assertIn('not automatically proof of a loan',result.json()['answer'])
if __name__=='__main__':unittest.main()
