"""Synthetic core API tests. No credentials or real records."""
import io
import unittest
from contextlib import contextmanager
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pypdf import PdfReader
from backend.cloud_auth import verified_identity
from backend import cloud_original as original

A='f3000000-0000-4000-8000-000000000001'
ID='f3000000-0000-4000-8000-000000000011'
RECORD={'document_id':ID,'filename':'fixture.txt','chunk_no':0,'page_no':None,'content':'10 January 2024: Sample loan.'}

class Cursor:
    def __init__(self,rows):self.rows=iter(rows);self.calls=[]
    def execute(self,q,args=None):self.calls.append((q,args))
    def fetchone(self):return next(self.rows)
    def fetchall(self):return next(self.rows)
@contextmanager
def fake_db(c):yield c

class OriginalTest(unittest.TestCase):
    def setUp(self):
        self.app=FastAPI();self.app.include_router(original.router);self.c=TestClient(self.app)
    def identity(self):self.app.dependency_overrides[verified_identity]=lambda:('fixture',A,'fixture@example.invalid')
    def test_auth(self):
        for path in ['/workspace/overview','/workspace/analytics','/workspace/cases/'+ID+'/records','/workspace/cases/'+ID+'/timeline','/workspace/cases/'+ID+'/report']:
            self.assertEqual(self.c.get('/api/member'+path).status_code,401)
        self.assertEqual(self.c.patch('/api/member/chat/sessions/'+ID,json={'title':'x'}).status_code,401)
    def test_wrong_case_denied_before_read(self):
        self.identity()
        for suffix in ['records','records/1','timeline','report']:
            c=Cursor([None])
            with patch.object(original,'db',return_value=fake_db(c)):
                self.assertEqual(self.c.get('/api/member/workspace/cases/'+ID+'/'+suffix).status_code,404)
            self.assertEqual(len(c.calls),1)
            self.assertIn('owner_id=%s',c.calls[0][0])
            self.assertEqual(c.calls[0][1][0],A)
    def test_records(self):
        self.identity();c=Cursor([{'title':'Sample'},[RECORD]])
        with patch.object(original,'db',return_value=fake_db(c)):
            r=self.c.get('/api/member/workspace/cases/'+ID+'/records')
            self.assertEqual(r.status_code,200);self.assertNotIn('content',r.json()['records'][0])
        self.assertIn('p.owner_id=d.owner_id',c.calls[1][0])
        self.assertEqual(c.calls[1][1][0],A)
    def test_report_is_pdf_and_cites_original(self):
        reader=PdfReader(io.BytesIO(original.report_bytes('Sample',[RECORD])))
        t=' '.join(p.extract_text() for p in reader.pages)
        self.assertIn('[S1]',t);self.assertIn('fixture.txt',t);self.assertIn('Sample loan',t)
    def test_date_extraction(self):
        self.assertEqual(original.timeline_rows([RECORD])[0]['date'],'2024-01-10')
        self.assertEqual(original.timeline_rows([{**RECORD,'content':'31/02/2024 invalid'}]),[])
    def test_rename_scope(self):
        self.identity();c=Cursor([None])
        with patch.object(original,'db',return_value=fake_db(c)):
            self.assertEqual(self.c.patch('/api/member/chat/sessions/'+ID,json={'title':'Test'}).status_code,404)
        self.assertEqual(len(c.calls),1)
if __name__=='__main__':unittest.main()
