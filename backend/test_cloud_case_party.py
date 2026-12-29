"""Synthetic party-reference and selected-case route regressions."""
import os
import re
import unittest
from unittest.mock import patch
from uuid import UUID
from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend import cloud_case_party as party,cloud_case_preparation as prep,cloud_chat as chat
from backend.cloud_auth import verified_identity
from backend.test_cloud_chat import Cursor,fake_db,A,ID
from backend.test_cloud_judgment_digest import fixture,row

def records():
    rows=fixture()
    rows[2]={**rows[2],'content':rows[2]['content'].replace('Unrelated Party','Kiran Patel')}
    rows[0]={**rows[0],'content':rows[0]['content'].replace('J U D G M E N T','EXAMPLE PERSON …APPELLANT(S)\nVERSUS\nROHAN MEHTA & ORS. …RESPONDENT(S)\nJ U D G M E N T').replace('left by Example Parent','left by late Example Parent')}
    return rows

class PartyReferenceTest(unittest.TestCase):
    def test_reference_forms(self):
        for q,name in (
            ('Example Parent this is me so tell me Where is my case weak?','Example Parent'),
            ('example person this is me','example person'),
            ('I am Example Person, where is my case weak?','Example Person'),
            ('I represent Rohan Mehta. Where is my case weak?','Rohan Mehta'),
            ('My name is Example Person','Example Person'),
            ('Rohan Mehta is my client','Rohan Mehta'),
        ):
            self.assertEqual(party.stated_reference(q).name,name,q)
        for q in ('Who is Example Person?','I am the defendant','I am not Example Person','I am very tired','I am a lawyer','My case is weak'):
            self.assertIsNone(party.stated_reference(q),q)
    def test_deceased_name_clarification_with_citations(self):
        a,s=prep.analyze('Example Parent this is me so tell me Where is my case weak?',records(),[])
        self.assertIn('Clarify your connection',a)
        self.assertIn('deceased',a)
        self.assertIn('representing their estate',a)
        self.assertIn('EXAMPLE PERSON — appellant',a)
        self.assertIn('ROHAN MEHTA & ORS. — respondent',a)
        self.assertNotIn('Review for:',a)
        self.assertNotIn('Where the case may be weak',a)
        self.assertTrue(s)
        self.assertTrue(all(1<=int(n)<=len(s) for n in re.findall(r'\[S(\d+)\]',a)))
    def test_actual_named_parties_get_role_specific_analysis(self):
        for question,tag in (
            ('Example Person this is me so tell me Where is my case weak?','Appellant'),
            ('I represent Rohan Mehta. Where is my case weak?','Respondent'),
        ):
            a,s=prep.analyze(question,records(),[])
            self.assertIn('Review for:** '+tag,a)
            self.assertIn('not as verification of identity',a)
            self.assertNotIn('I will cover both sides',a)
            self.assertIn('What to check:',a)
            self.assertTrue(s)
    def test_later_explicit_role_supersedes_name(self):
        hist=[{'question':'Example Parent this is me so tell me Where is my case weak?'}]
        a,_=prep.analyze('I am the defendant',records(),[],hist)
        self.assertIn('Review for:** Defendant',a)
        self.assertNotIn('Clarify your connection',a)
        hist.append({'question':'I am the defendant'})
        a,_=prep.analyze('What mistakes should I investigate?',records(),[],hist)
        self.assertIn('Review for:** Defendant',a)
    def test_unmatched_or_other_case_does_not_assign_a_role(self):
        for q in ('Kiran Patel this is me so tell me Where is my case weak?','Example Person this is me so tell me Where is my case weak?'):
            a,_=prep.analyze(q,records()+[row(1,'The respondent disputes the invoice for INR 5000.','primary')],[])
            self.assertIn('Clarify your connection',a)
            self.assertNotIn('Review for:',a)
        a,_=prep.analyze('My name is Kiran Patel. Where is my case weak?',records(),[])
        self.assertNotIn('Review for:',a)
        self.assertIn('could not reliably match',a)
    def test_primary_role_labels_and_nonparty_mentions(self):
        rows=[row(1,'The plaintiff Meera Kapoor filed a petition regarding property ownership. The defendant Rohan Singh disputes the claim. The witness Anil Kumar signed an affidavit.','pleading')]
        for q,role_name in [('I am Meera Kapoor, where is my case weak?','Plaintiff'),('I am Rohan Singh, where is my case weak?','Defendant')]:
            a,_=prep.analyze(q,rows,[])
            self.assertIn('Review for:** '+role_name,a)
        a,_=prep.analyze('Anil Kumar this is me so tell me Where is my case weak?',rows,[])
        self.assertIn('mentioned',a)
        self.assertNotIn('Review for:',a)
    def test_name_only_followup_never_calls_external_model(self):
        app=FastAPI();app.include_router(chat.router)
        app.dependency_overrides[verified_identity]=lambda:('fixture',A,'fixture@example.invalid')
        client=TestClient(app)
        session={'id':UUID(ID),'case_id':UUID(ID),'title':'Case'}
        history=[{'question':'Where is my case weak?','seq':1,'status':'retrieved','sources':[]}]
        rows=records();inventory=[{'filename':'judgment.pdf','document_id':'synthetic','index_status':'ready','chunks':len(rows)}]
        q='Example Parent this is me'
        self.assertTrue(prep.continued(q,history))
        a,s=prep.analyze(q,rows,inventory,history)
        first=Cursor([session,history,{'ok':1},rows,inventory])
        saved={'id':UUID(ID),'seq':2,'question':q,'answer':a,'status':'retrieved','sources':s}
        reservation=Cursor([session,[],{'n':1,'latest':1},None,{'n':0},saved])
        with patch.dict(os.environ,{'JC_AI_PROVIDER':'groq','GROQ_API_KEY':'gsk_fixture'},clear=True),patch.object(chat,'db',side_effect=[fake_db(first),fake_db(reservation)]),patch.object(chat.qwen,'generate') as generate,patch.object(chat,'retrieve') as retrieve:
            result=client.post('/api/member/chat/sessions/'+ID+'/turns',json={'question':q,'use_ollama':True,'allow_private_ai':True})
        self.assertEqual(result.status_code,201,result.text)
        generate.assert_not_called();retrieve.assert_not_called()
        self.assertIn('deceased',result.json()['answer'])
        sql,args=next((sql,args) for sql,args in first.calls if 'CROSS JOIN LATERAL' in sql)
        self.assertIn('d.owner_id=%s AND d.case_id=%s',sql)
        self.assertEqual(args[:2],(A,UUID(ID)))
if __name__=='__main__':unittest.main()
