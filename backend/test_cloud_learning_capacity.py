"""Quota regression tests with an imported public corpus; no live data or credentials."""
import unittest
from contextlib import contextmanager
from unittest.mock import patch
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from backend import cloud_learning as learning

OWNER='f2000000-0000-4000-8000-000000000001'
IDENTITY=('fixture',OWNER,'fixture@example.invalid')

class Cursor:
    """Model owner, count, duplicate, storage and writes for quota regression."""
    def __init__(self,private=10,public=900,size=154*1024**2,owner=True,duplicate=None):
        self.private=private; self.public=public; self.size=size
        self.owner=owner; self.duplicate=duplicate; self.calls=[]; self.row=None
    def execute(self,sql,params=None):
        self.calls.append((sql,params))
        if 'workspace_admins' in sql:
            self.row={'ok':1} if self.owner else None
        elif 'SELECT count(*)' in sql:
            assert params==(OWNER,)
            # The obsolete query counted public imports too.
            self.row={'n':self.private if "studio_metadata->>'kind' IN ('document','lesson')" in sql else self.private+self.public}
        elif 'pg_database_size' in sql:
            self.row={'n':self.size}
        elif "studio_metadata->>'sha256'" in sql:
            self.row={'id':self.duplicate} if self.duplicate else None
        else:
            self.row=None
    def fetchone(self):return self.row

@contextmanager
def fake_db(c):
    yield c

class LearningCapacityTests(unittest.TestCase):
    def app(self,c):
        app=FastAPI(); app.include_router(learning.router)
        app.dependency_overrides[learning.verified_identity]=lambda:IDENTITY
        return TestClient(app)
    def test_imported_public_reference_library_does_not_consume_studio_quota(self):
        c=Cursor(private=10,public=900)
        learning.capacity(c,OWNER)
        self.assertIn(learning.STUDIO_ITEMS_SQL,c.calls[0][0])
        self.assertEqual(c.calls[0][1],(OWNER,))
        self.assertIn('pg_database_size',c.calls[1][0])
    def test_actual_private_entry_limit_remains(self):
        learning.capacity(Cursor(private=499,public=900),OWNER)
        with self.assertRaises(HTTPException) as e:
            learning.capacity(Cursor(private=500),OWNER)
        self.assertEqual((e.exception.status_code,e.exception.detail),(409,'Learning Studio item limit reached.'))
    def test_database_safety_limit_still_applies_to_total_database(self):
        with self.assertRaises(HTTPException) as e:
            learning.capacity(Cursor(private=10,size=learning.MAX_DB),OWNER)
        self.assertEqual((e.exception.status_code,e.exception.detail),(409,'Cloud database storage limit reached.'))
    def test_owner_upload_saves_new_document_after_import(self):
        c=Cursor()
        with patch.object(learning,'db',side_effect=lambda _:fake_db(c)),patch.object(learning,'extract_bounded',return_value={'index_status':'ready','chunks':[{'page_no':1,'content':'Synthetic fixture text.'}]}) as extractor:
            r=self.app(c).post('/api/learning/documents?filename=fixture.txt',content=b'Synthetic fixture text.',headers={'Content-Type':'application/octet-stream'})
        self.assertEqual(r.status_code,201,r.text)
        self.assertEqual(r.json()['passages'],1)
        self.assertFalse(r.json()['duplicate'])
        self.assertTrue(any('INSERT INTO jc_cloud.knowledge_sources' in q for q,_ in c.calls))
        self.assertTrue(any('INSERT INTO jc_cloud.knowledge_chunks' in q for q,_ in c.calls))
        extractor.assert_called_once()
    def test_owner_lesson_can_be_saved_after_import(self):
        c=Cursor()
        with patch.object(learning,'db',side_effect=lambda _:fake_db(c)):
            r=self.app(c).post('/api/learning/lessons',json={'question':'Synthetic question?','answer':'Synthetic answer.'})
        self.assertEqual(r.status_code,201,r.text)
        self.assertEqual(r.json()['state'],'draft')
    def test_nonowner_cannot_upload(self):
        c=Cursor(owner=False)
        with patch.object(learning,'db',side_effect=lambda _:fake_db(c)),patch.object(learning,'extract_bounded') as extractor:
            r=self.app(c).post('/api/learning/documents?filename=fixture.txt',content=b'fixture',headers={'Content-Type':'application/octet-stream'})
        self.assertEqual(r.status_code,403,r.text)
        extractor.assert_not_called()
        self.assertFalse(any('INSERT INTO' in q for q,_ in c.calls))
    def test_duplicate_does_not_consume_new_quota(self):
        c=Cursor(private=500,duplicate='f2000000-0000-4000-8000-000000000021')
        with patch.object(learning,'db',side_effect=lambda _:fake_db(c)),patch.object(learning,'extract_bounded',return_value={'index_status':'ready','chunks':[{'page_no':1,'content':'Synthetic fixture.'}]}):
            r=self.app(c).post('/api/learning/documents?filename=fixture.txt',content=b'fixture',headers={'Content-Type':'application/octet-stream'})
        self.assertEqual(r.status_code,200,r.text)
        self.assertTrue(r.json()['duplicate'])
        self.assertFalse(any('INSERT INTO' in q for q,_ in c.calls))

if __name__=='__main__':
    unittest.main()
