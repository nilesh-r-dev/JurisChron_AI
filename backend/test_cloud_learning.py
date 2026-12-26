"""Synthetic Learning Studio authorization and API contract tests."""
import unittest
import hashlib
from contextlib import contextmanager
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend.cloud_auth import verified_identity
from backend import cloud_learning as ls

OWNER='fixture-owner@example.invalid'
MEMBER='fixture-member@example.invalid'
A='00000000-0000-4000-8000-000000000001'
D='00000000-0000-4000-8000-000000000002'
DOC={'id':D,'status':'draft','title':'fixture.pdf','studio_metadata':{'kind':'document','filename':'fixture.pdf','original_state':'published'}}
LESSON={'id':D,'status':'draft','studio_metadata':{'kind':'lesson','question':'Question?','answer':'Answer.','source_note':'Fixture'}}

class Cursor:
    def __init__(self,rows):self.rows=iter(rows);self.calls=[]
    def execute(self,sql,args=None):self.calls.append((sql,args))
    def fetchone(self):return next(self.rows)
    def fetchall(self):return next(self.rows)

@contextmanager
def fake_db(c):yield c

class LearningTests(unittest.TestCase):
    def setUp(self):
        app=FastAPI();app.include_router(ls.router);self.app=app;self.client=TestClient(app)
        # Exercise the exact-email check without committing the real owner's email.
        owner=patch.object(ls,'OWNER_EMAIL_SHA256',hashlib.sha256(OWNER.encode()).hexdigest())
        owner.start();self.addCleanup(owner.stop)
    def identity(self,email=OWNER):
        self.app.dependency_overrides[verified_identity]=lambda:('fixture',A,email)
    def requests(self):
        return [('GET','/health',{}),('GET','/library',{}),('GET','/documents/'+D+'/passages',{}),
                ('POST','/lessons',{'json':{'question':'Test question','answer':'Test answer'}}),
                ('POST','/chat',{'json':{'question':'Test topic'}}),
                ('PATCH','/library/document/'+D,{'json':{'state':'private'}}),
                ('DELETE','/library/document/'+D,{}),
                ('POST','/documents?filename=fixture.txt',{'content':b'fixture','headers':{'content-type':'application/octet-stream'}})]
    def test_anonymous_denied_everywhere(self):
        for method,path,opts in self.requests():
            self.assertEqual(self.client.request(method,'/api/learning'+path,**opts).status_code,401,(method,path))
    def test_member_denied_before_data_or_write(self):
        self.identity()
        for method,path,opts in self.requests():
            c=Cursor([None])
            with patch.object(ls,'db',return_value=fake_db(c)):
                self.assertEqual(self.client.request(method,'/api/learning'+path,**opts).status_code,403,(method,path))
            self.assertEqual(len(c.calls),1)
            self.assertIn('workspace_admins',c.calls[0][0])
    def test_member_access_only_returns_boolean(self):
        self.identity(MEMBER);c=Cursor([{'ok':1}])
        with patch.object(ls,'db',return_value=fake_db(c)) as database:
            self.assertEqual(self.client.get('/api/learning/access').json(),{'owner':False})
            database.assert_not_called()
    def test_other_verified_admin_denied_before_database(self):
        self.identity(MEMBER)
        for method,path,opts in self.requests():
            with patch.object(ls,'db') as database:
                self.assertEqual(self.client.request(method,'/api/learning'+path,**opts).status_code,403,(method,path))
                database.assert_not_called()
    def test_owner_address_still_requires_admin_membership(self):
        self.identity();c=Cursor([None])
        with patch.object(ls,'db',return_value=fake_db(c)):
            self.assertEqual(self.client.get('/api/learning/access').json(),{'owner':False})
    def test_verified_owner_access(self):
        self.identity(OWNER.upper());c=Cursor([{'ok':1}])
        with patch.object(ls,'db',return_value=fake_db(c)):
            self.assertEqual(self.client.get('/api/learning/access').json(),{'owner':True})
    def test_owner_library_and_review_status(self):
        self.identity();c=Cursor([{'ok':1},[DOC,LESSON]])
        with patch.object(ls,'db',return_value=fake_db(c)):
            r=self.client.get('/api/learning/library')
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.json()['documents'][0]['original_state'],'published')
        self.assertEqual(r.json()['documents'][0]['state'],'draft')
        self.assertEqual(r.json()['lessons'][0]['answer'],'Answer.')
        self.assertIn('created_by=%s',c.calls[1][0])
    def test_wrong_owner_document_denied(self):
        self.identity();c=Cursor([{'ok':1},None])
        with patch.object(ls,'db',return_value=fake_db(c)):
            self.assertEqual(self.client.get('/api/learning/documents/'+D+'/passages').status_code,404)
        self.assertIn('created_by=%s',c.calls[1][0])
        self.assertEqual(len(c.calls),2)
    def test_owner_passages(self):
        self.identity();c=Cursor([{'ok':1},DOC,{'n':1},[{'rowid':0,'location':'P1','text':'Fixture'}]])
        with patch.object(ls,'db',return_value=fake_db(c)):
            r=self.client.get('/api/learning/documents/'+D+'/passages')
        self.assertEqual(r.json()['passages'][0]['text'],'Fixture')
    def test_publish_not_enabled_even_for_owner(self):
        self.identity();c=Cursor([{'ok':1},DOC])
        with patch.object(ls,'db',return_value=fake_db(c)):
            r=self.client.patch('/api/learning/library/document/'+D,json={'state':'published','confirm':True})
        self.assertEqual(r.status_code,409)
        self.assertFalse(any(sql.lstrip().startswith('UPDATE') for sql,_ in c.calls))
    def test_owner_review_and_lesson_draft(self):
        self.identity();c=Cursor([{'ok':1},DOC])
        with patch.object(ls,'db',return_value=fake_db(c)):
            r=self.client.patch('/api/learning/library/document/'+D,json={'state':'private'})
        self.assertEqual(r.json()['state'],'private')
        self.assertEqual(c.calls[-1][1][0],'archived')
        c=Cursor([{'ok':1},{'n':0},{'n':1}])
        with patch.object(ls,'db',return_value=fake_db(c)):
            r=self.client.post('/api/learning/lessons',json={'question':'Question?','answer':'Answer.'})
        self.assertEqual(r.status_code,201)
        self.assertIn("'draft'",c.calls[-2][0])
    def test_exact_lesson_search(self):
        self.identity();c=Cursor([{'ok':1},LESSON])
        with patch.object(ls,'db',return_value=fake_db(c)):
            r=self.client.post('/api/learning/chat',json={'question':'Question?'})
        self.assertEqual(r.json()['answer'],'Answer.')
        self.assertIn('created_by=%s',c.calls[-1][0])
    def test_upload_rejects_large_or_unsupported_before_extract(self):
        self.identity()
        for path,data,code in [('fixture.exe',b'test',415),('fixture.txt',b'x'*(ls.MAX_BYTES+1),413)]:
            with patch.object(ls,'authorize'),patch.object(ls,'store_upload') as f:
                r=self.client.post('/api/learning/documents?filename='+path,content=data,headers={'content-type':'application/octet-stream'})
                self.assertEqual(r.status_code,code)
                f.assert_not_called()
    def test_cloud_upload_duplicate_and_draft(self):
        self.identity()
        rows=[{'ok':1},{'ok':1},None,{'n':0},{'n':1}]
        # Authorize first, then use the guarded write transaction.
        with patch.object(ls,'authorize'),patch.object(ls,'db',return_value=fake_db(Cursor(rows[1:]))),patch.object(ls,'extract_bounded',return_value={'index_status':'ready','chunks':[{'page_no':1,'content':'Fixture'}]}):
            r=self.client.post('/api/learning/documents?filename=fixture.txt',content=b'Fixture',headers={'content-type':'application/octet-stream'})
            self.assertEqual(r.status_code,201)
            self.assertEqual(r.json()['passages'],1)

if __name__=='__main__':unittest.main()
