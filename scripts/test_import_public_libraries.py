import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock,patch
from import_public_libraries import plan, migrate, official, Stop

class PublicImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        for folder in ('legal_library','judgment_library','google_auth'):
            (self.root/folder).mkdir()
        self.email='owner@example.test'
        (self.root/'google_auth/config.json').write_text(json.dumps({'owner_email':self.email}))
        self.law=self.root/'legal_library/law_index.db';self.judgment=self.root/'judgment_library/judgments.db'
        with sqlite3.connect(self.law) as c:
            c.executescript("""
                CREATE TABLE law_books(filename TEXT,title TEXT,source_url TEXT);
                CREATE TABLE law_pages(filename TEXT,page_number INTEGER,text TEXT);
                CREATE TABLE section_candidates(filename TEXT,number TEXT,page_number INTEGER,char_offset INTEGER,heading TEXT);
                INSERT INTO law_books VALUES('Constitution.pdf','Constitution of India','https://legislative.gov.in/fixture.pdf'),
                    ('bad.pdf','Private marker','https://example.test/private.pdf');
                INSERT INTO law_pages VALUES('Constitution.pdf',1,'CONTENTS 191. fixture heading'),
                    ('Constitution.pdf',2,'1. Name and territory. Fixture text.'),
                    ('Constitution.pdf',3,'191. Fixture public source.'),
                    ('Constitution.pdf',4,'192. Another fixture.'),
                    ('bad.pdf',1,'SECRET_MARKER');
                INSERT INTO section_candidates VALUES('Constitution.pdf','1',2,0,'Name and territory'),
                    ('Constitution.pdf','191',3,0,'Fixture public source'),
                    ('Constitution.pdf','192',4,0,'Another fixture');
            """)
        with sqlite3.connect(self.judgment) as c:
            c.executescript("""
                CREATE TABLE judgments(id TEXT,title TEXT,source_url TEXT);
                CREATE VIRTUAL TABLE pages USING fts5(judgment_id UNINDEXED,page_number UNINDEXED,title,body);
                INSERT INTO judgments VALUES('j1','Public fixture','https://api.sci.gov.in/j.pdf');
                INSERT INTO pages VALUES('j1',1,'Public fixture','A synthetic judgment.');
            """)
    def test_read_only_and_exact_source_filter(self):
        before=(self.law.read_bytes(),self.judgment.read_bytes())
        items,stats=plan(self.root,self.root,self.email)
        self.assertEqual(stats['cloud_sources'],2)
        self.assertEqual(stats['law_skipped_unverified_url'],1)
        self.assertNotIn('SECRET_MARKER',str(items))
        exact=[x for x in items[0]['chunks'] if x[0].startswith('Article 191')]
        self.assertEqual(exact,[('Article 191 · PDF page 3','191. Fixture public source.')])
        self.assertEqual(before,(self.law.read_bytes(),self.judgment.read_bytes()))
        newer,_=plan(self.root,self.root,self.email)
        self.assertEqual([x['meta'] for x in items],[x['meta'] for x in newer])
    def test_wrong_owner_fails(self):
        with self.assertRaises(Stop):plan(self.root,self.root,'wrong@example.test')
    def test_unsafe_links(self):
        for url in ('http://sci.gov.in/x','https://sci.gov.in.evil.test/x','https://x@sci.gov.in/x','https://sci.gov.in:8080/','file:///private'):
            self.assertFalse(official(url))
    def test_commit_only_after_verification(self):
        items,_=plan(self.root,self.root,self.email)
        conn=MagicMock();conn.__enter__.return_value=conn
        cursor=conn.cursor.return_value.__enter__.return_value
        cursor.fetchone.side_effect=[{'status':'draft'},{'status':'published'},{'n':123},{'status':'published'},{'status':'published'}]
        with patch('import_public_libraries.connect_pg',return_value=conn),patch('import_public_libraries.guard',return_value='uid'),patch('import_public_libraries.write_items',return_value=0):
            self.assertEqual(migrate(items,self.email,'fixture-pass','system'),0)
        conn.commit.assert_called_once()
        self.assertTrue(all('studio_metadata' in x.args[0] for x in cursor.execute.call_args_list if x.args[0].strip().startswith('UPDATE')))
    def test_failure_rolls_back(self):
        items,_=plan(self.root,self.root,self.email)
        conn=MagicMock();conn.__enter__.return_value=conn
        with patch('import_public_libraries.connect_pg',return_value=conn),patch('import_public_libraries.guard',return_value='uid'),patch('import_public_libraries.write_items',side_effect=Stop('fixture')):
            with self.assertRaises(Stop):migrate(items,self.email,'fixture','system')
        conn.commit.assert_not_called()
if __name__=='__main__':unittest.main()
