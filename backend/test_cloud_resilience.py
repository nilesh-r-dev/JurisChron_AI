import unittest
from contextlib import contextmanager
from unittest.mock import patch
from psycopg.errors import QueryCanceled
from backend import cloud_chat as chat

class Cursor:
    def __init__(self):
        self.connection=self
        self.rolled_back=False
        self.calls=[]
    @contextmanager
    def transaction(self):
        try:
            yield
        except Exception:
            self.rolled_back=True
            raise
    def execute(self,sql):
        self.calls.append(sql)

class ResilienceTests(unittest.TestCase):
    def test_timeout_recovers_savepoint_and_does_not_claim_absence(self):
        cursor=Cursor()
        state={}
        with patch.object(chat.shared,'search',side_effect=QueryCanceled()):
            self.assertEqual(chat.bounded_public_search(cursor,'Article 21',diagnostics=state),[])
        self.assertTrue(cursor.rolled_back)
        self.assertTrue(state['timed_out'])
        self.assertEqual(chat.search_timeout_answer('Article 21',[])[0],'unavailable')
    def test_success_restores_statement_timeout(self):
        cursor=Cursor()
        state={}
        with patch.object(chat.shared,'search',return_value=[{'content':'fixture'}]):
            self.assertEqual(len(chat.bounded_public_search(cursor,'Article 21',diagnostics=state)),1)
        self.assertEqual(cursor.calls,["SET LOCAL statement_timeout='4500ms'","SET LOCAL statement_timeout='8s'"])
        self.assertFalse(state)
    def test_other_errors_are_not_suppressed(self):
        with patch.object(chat.shared,'search',side_effect=RuntimeError('unexpected')):
            with self.assertRaises(RuntimeError):
                chat.bounded_public_search(Cursor(),'Article 21',diagnostics={})
    def test_request_local_duplicate_search_reuses_evidence(self):
        with patch.object(chat,'chat_topics',return_value=['Article 21','Article 21']),patch.object(chat.shared,'search',return_value=[{'source_id':'1','chunk_no':1}]) as search:
            self.assertEqual(len(chat.public_chat_sources(None,'Article 21')),1)
            search.assert_called_once()
