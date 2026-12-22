import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from import_owner_workspace import (Stop,Storage,build_plan,history_sources,source_chunks,stable)
from test_owner_migration_preview import make_db
OWNER='owner@example.invalid'

class ImportTests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.root=Path(self.t.name)/'project'
        self.local=Path(self.t.name)/'local'
        self.cid,self.did,self.sid=[str(uuid4()) for i in range(3)]
        self.stamp='2026-01-02T10:00:00+00:00'
        self.pages=self.root/'backend'/'vector_store'/'page_records'
        self.pages.mkdir(parents=True)
        self.up=self.root/'backend'/'uploads';self.up.mkdir()
        self.local.mkdir()
        (self.local/'google_auth').mkdir()
        (self.local/'google_auth'/'config.json').write_text(json.dumps({'owner_email':OWNER,'client_secret':'never-print'}))
        make_db(self.root/'database'/'jurischron.db',f'''
        CREATE TABLE cases(case_id TEXT PRIMARY KEY,identity_json TEXT,first_imported_at TEXT,last_synced_at TEXT);
        CREATE TABLE documents(case_id TEXT, document_key TEXT, document_id TEXT, filename TEXT);
        CREATE TABLE timeline_events(id INTEGER);
        INSERT INTO cases VALUES('{self.cid}','{{"case_number":{{"TEST-1":"fixture"}}}}','{self.stamp}','{self.stamp}');
        INSERT INTO documents VALUES('{self.cid}','{self.did}','{self.did}','fixture.pdf');
        ''')
        self.raw=self.up/(self.did+'.pdf')
        self.raw.write_bytes(b'%PDF-fixture')
        # Much bigger saved index than a standard cloud document allows.
        self.records=[{'filename':'fixture.pdf','source_document_id':self.did,'file_type':'pdf','page_number':i+1,'lines':[{'text':f'Fixture page {i+1} medical-free synthetic text'}]} for i in range(180)]
        (self.pages/(self.cid+'.json')).write_text(json.dumps(self.records))
        make_db(self.local/'chat_sessions.db',f'''
        CREATE TABLE chat_sessions(id TEXT PRIMARY KEY,case_id TEXT,created_at TEXT);
        CREATE TABLE chat_turns(id INTEGER,session_id TEXT,question TEXT,response_json TEXT,created_at TEXT);
        CREATE TABLE chat_session_titles(session_id TEXT,title TEXT);
        INSERT INTO chat_sessions VALUES('{self.sid}','{self.cid}','{self.stamp}');
        INSERT INTO chat_session_titles VALUES('{self.sid}','Original title');
        ''')
        with sqlite3.connect(self.local/'chat_sessions.db') as c:
            c.execute('INSERT INTO chat_turns VALUES(?,?,?,?,?)',(1,self.sid,'Question',json.dumps({'answer':'Original answer [S7]','status':'queued','sources':[{'document_id':self.did,'filename':'fixture.pdf','text':'Fixture text','citation_id':'S7','page_number':180}]}),self.stamp))
        make_db(self.local/'learning_studio.db','CREATE TABLE ls_documents(id TEXT); CREATE TABLE ls_passages(text TEXT); CREATE TABLE ls_lessons(id TEXT);')

    def test_plan_preserves_ids_dates_chat_and_full_index(self):
        before={p:p.read_bytes() for p in Path(self.t.name).rglob('*') if p.is_file()}
        data,cases,docs,sessions,turns=build_plan(self.root,self.local)
        self.assertEqual(cases[0]['id'],self.cid)
        self.assertEqual(len(docs[0]['chunks']),180)
        self.assertEqual(docs[0]['chunks'][-1]['page_no'],180)
        self.assertEqual(docs[0]['sha256'],hashlib.sha256(self.raw.read_bytes()).hexdigest())
        self.assertEqual(sessions[0]['id'],self.sid)
        self.assertEqual(sessions[0]['title'],'Original title')
        self.assertEqual(turns[0]['answer'],'Original answer [S7]')
        self.assertEqual(turns[0]['status'],'historical')
        self.assertEqual(turns[0]['sources'][0]['citation_id'],'S7')
        self.assertEqual(turns[0]['sources'][0]['document_id'],docs[0]['id'])
        self.assertEqual(turns[0]['id'],build_plan(self.root,self.local)[4][0]['id'])
        self.assertEqual(before,{p:p.read_bytes() for p in Path(self.t.name).rglob('*') if p.is_file()})

    def test_missing_file_stops(self):
        self.raw.unlink()
        with self.assertRaises(Stop):build_plan(self.root,self.local)

    def test_wrong_owner_stops(self):
        (self.local/'google_auth'/'config.json').write_text(json.dumps({'owner_email':'other@example.com'}))
        with self.assertRaises(Stop):build_plan(self.root,self.local,OWNER)

    def test_long_text_and_docx_reference(self):
        long='x'*4000
        chunks=source_chunks([{'paragraph_number':22,'lines':[{'text':long}]}],False)
        self.assertEqual(''.join(c['content'] for c in chunks),'Paragraph 22\n'+long)
        self.assertTrue(all(len(c['content'])<=1500 for c in chunks))

    def test_historical_sources_never_map_another_case_document(self):
        out=history_sources([{'document_id':self.did,'text':'excerpt','source_url':'file:///private'}],str(uuid4()),{(self.cid,self.did):'id'})
        self.assertIsNone(out[0]['document_id'])
        self.assertNotIn('source_url',out[0])

    def test_storage_idempotent_and_integrity(self):
        class Fake(Storage):
            def __init__(self):self.files={};self.posts=0
            def request(self,method,path,data=None,media=None):
                if method=='GET':return (200,self.files[path]) if path in self.files else (404,b'')
                self.posts+=1;self.files[path]=data;return 200,b''
        store=Fake()
        d=build_plan(self.root,self.local)[2][0]
        owner=str(uuid4())
        path=store.ensure(owner,d)
        self.assertEqual(store.ensure(owner,d),path)
        self.assertEqual(store.posts,1)
        store.files[path]=b'wrong'
        with self.assertRaises(Stop):store.ensure(owner,d)
        self.assertEqual(store.posts,1)

if __name__=='__main__':unittest.main()
