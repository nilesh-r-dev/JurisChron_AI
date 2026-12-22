"""Synthetic-only tests for read-only Learning Studio migration."""
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock,patch
from uuid import uuid4
from import_learning_studio import read_plan, summary, verify_item, write_items, migrate, Stop

class LearningImportTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.local=Path(self.tmp.name)
        (self.local/'google_auth').mkdir()
        self.email='owner@example.test'
        (self.local/'google_auth'/'config.json').write_text(json.dumps({'owner_email':self.email}))
        self.db=self.local/'learning_studio.db'
        self.doc=str(uuid4())
        self.lesson=str(uuid4())
        stamp='2026-12-01T00:00:00+00:00'
        with sqlite3.connect(self.db) as c:
            c.executescript("""
            CREATE TABLE ls_documents(id TEXT PRIMARY KEY,filename TEXT,sha256 TEXT,state TEXT,warnings TEXT,created_at TEXT,updated_at TEXT);
            CREATE VIRTUAL TABLE ls_passages USING fts5(document_id UNINDEXED,location UNINDEXED,text);
            CREATE TABLE ls_lessons(id TEXT PRIMARY KEY,question TEXT,question_key TEXT,answer TEXT,source_note TEXT,state TEXT,created_at TEXT,updated_at TEXT);
            CREATE TABLE ls_web_sources(document_id TEXT PRIMARY KEY,url TEXT,fetched_at TEXT,official INTEGER);
            """)
            c.execute('INSERT INTO ls_documents VALUES(?,?,?,?,?,?,?)',(self.doc,'Fixture.pdf','a'*64,'published','Review note',stamp,stamp))
            c.execute('INSERT INTO ls_passages VALUES(?,?,?)',(self.doc,'Page 1','Fixture passage: exact text.'))
            c.execute('INSERT INTO ls_passages VALUES(?,?,?)',(self.doc,'Page 2','दुसरा परिच्छेद'))
            c.execute('INSERT INTO ls_lessons VALUES(?,?,?,?,?,?,?,?)',(self.lesson,'Question?','question','Answer.','Source note','private',stamp,stamp))
            c.execute('INSERT INTO ls_web_sources VALUES(?,?,?,?)',(self.doc,'https://example.test/doc',stamp,0))

    def test_preview_preserves_records_and_is_read_only(self):
        before=hashlib.sha256(self.db.read_bytes()).hexdigest()
        items=read_plan(self.local,self.email)
        self.assertEqual(summary(items),{'documents':1,'lessons':1,'document_passages':2,'website_references':1,'original_states':{'published':1,'private':1},'cloud_sources':2,'cloud_chunks':3})
        self.assertEqual(items[0]['chunks'][1],('Page 2','दुसरा परिच्छेद'))
        self.assertEqual(items[0]['meta']['website']['url'],'https://example.test/doc')
        self.assertEqual(items[1]['meta']['answer'],'Answer.')
        self.assertEqual(items,read_plan(self.local,self.email))
        self.assertEqual(before,hashlib.sha256(self.db.read_bytes()).hexdigest())

    def test_wrong_owner_and_orphans_stop(self):
        with self.assertRaises(Stop):read_plan(self.local,'wrong@example.test')
        with sqlite3.connect(self.db) as c:c.execute('INSERT INTO ls_passages VALUES(?,?,?)',(str(uuid4()),'P','Unlinked'))
        with self.assertRaises(Stop):read_plan(self.local,self.email)

    def test_inserts_drafts_and_only_verified_retries(self):
        item=read_plan(self.local,self.email)[0]
        c=MagicMock()
        with patch('import_learning_studio.verify_item',side_effect=[False,True]):
            self.assertEqual(write_items(c,'uid',[item]),0)
        sqls=[x.args[0] for x in c.execute.call_args_list]
        self.assertIn("'draft'",sqls[0])
        self.assertNotIn("'published'",sqls[0])
        self.assertEqual(len(sqls),2)
        c.reset_mock()
        with patch('import_learning_studio.verify_item',return_value=True):
            self.assertEqual(write_items(c,'uid',[item]),1)
        c.execute.assert_not_called()

    def test_verify_different_text_stops(self):
        s=read_plan(self.local,self.email)[0]
        c=MagicMock()
        c.fetchone.return_value=dict(owner='uid',title=s['title'],source_url=s['url'],source_type=s['type'],status='draft',meta=json.dumps(s['meta']))
        c.fetchall.return_value=[dict(chunk_no=0,locator='Page 1',content='wrong text')]
        with self.assertRaises(Stop):verify_item(c,'uid',s)

    def test_never_commit_failed_write(self):
        conn=MagicMock()
        conn.__enter__.return_value=conn
        with patch('import_learning_studio.connect_pg',return_value=conn),patch('import_learning_studio.guard',return_value='uid'),patch('import_learning_studio.write_items',side_effect=Stop('failed')):
            with self.assertRaises(Stop):migrate(read_plan(self.local,self.email),self.email,'fixture','system')
        conn.commit.assert_not_called()
