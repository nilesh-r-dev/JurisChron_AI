import sqlite3
import json
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4
from owner_migration_preview import inspect


def make_db(path, statements):
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    try:
        con.executescript(statements)
        con.commit()
    finally:
        con.close()


class PreviewTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'project'
        self.local = Path(self.temp.name) / 'local'
        self.root.mkdir()
        self.local.mkdir()
        cid, did, sid = map(str, (uuid4(), uuid4(), uuid4()))
        self.cid, self.did, self.sid = cid,did,sid
        (self.local/'google_auth').mkdir()
        (self.local/'google_auth'/'config.json').write_text(json.dumps({'owner_email':'owner@example.com','client_secret':'never-print-secret'}))
        make_db(self.root/'database'/'jurischron.db', f"""
            CREATE TABLE cases(case_id TEXT PRIMARY KEY);
            CREATE TABLE documents(case_id TEXT, document_id TEXT, filename TEXT);
            CREATE TABLE timeline_events(id INTEGER);
            INSERT INTO cases VALUES('{cid}');
            INSERT INTO documents VALUES('{cid}','{did}','example.pdf');
        """)
        self.pages=self.root/'backend'/'vector_store'/'page_records'
        self.pages.mkdir(parents=True)
        (self.pages/(cid+'.json')).write_text(json.dumps([{'filename':'example.pdf','source_document_id':did,'file_type':'pdf','page_number':1,'lines':[{'text':'Private case passage'}]}]))
        self.upload=self.root/'backend'/'uploads'
        self.upload.mkdir()
        self.raw=self.upload/(did+'.pdf')
        self.raw.write_bytes(b'%PDF-fixture')
        make_db(self.local/'chat_sessions.db', f"""
            CREATE TABLE chat_sessions(id TEXT PRIMARY KEY, case_id TEXT);
            CREATE TABLE chat_turns(id INTEGER, session_id TEXT, response_json TEXT);
            CREATE TABLE chat_session_titles(session_id TEXT, title TEXT);
            INSERT INTO chat_sessions VALUES('{sid}','{cid}');
            INSERT INTO chat_turns VALUES(1,'{sid}','{{"answer":"Private answer"}}');
        """)
        make_db(self.local/'learning_studio.db', 'CREATE TABLE ls_documents(id TEXT); CREATE TABLE ls_passages(text TEXT); CREATE TABLE ls_lessons(id TEXT);')

    def test_preview_counts_and_no_writes(self):
        before = {p:p.read_bytes() for p in Path(self.temp.name).rglob('*') if p.is_file()}
        d = inspect(self.root,self.local)
        self.assertEqual(d['owner_email'],'owner@example.com')
        self.assertEqual(d['cases_including_saved_page_records'],1)
        self.assertEqual(d['original_files_found'],1)
        self.assertEqual(d['chat_history']['turns'],1)
        self.assertEqual(d['checks'],{})
        self.assertNotIn('Private case passage',str(d))
        self.assertNotIn('Private answer',str(d))
        self.assertNotIn('never-print-secret',str(d))
        self.assertEqual(before,{p:p.read_bytes() for p in Path(self.temp.name).rglob('*') if p.is_file()})

    def test_missing_file(self):
        self.raw.unlink()
        d = inspect(self.root,self.local)
        self.assertEqual(d['checks']['missing_original_file'],1)
        self.assertEqual(d['original_files_found'],0)

    def test_orphan_page_and_upload(self):
        cid = str(uuid4())
        (self.pages/(cid+'.json')).write_text('[]')
        (self.upload/'unlinked.pdf').write_bytes(b'x')
        d = inspect(self.root,self.local)
        self.assertEqual(d['case_records_not_in_catalog'],1)
        self.assertEqual(d['unlinked_upload_files'],1)

    def test_broken_history_count(self):
        with sqlite3.connect(self.local/'chat_sessions.db') as c:
            c.execute("UPDATE chat_turns SET response_json='bad'")
        self.assertEqual(inspect(self.root,self.local)['chat_history']['unreadable_responses'],1)

if __name__=='__main__':
    unittest.main()
