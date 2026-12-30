import json
import os
import unittest
from contextlib import contextmanager
from unittest.mock import patch, MagicMock
from urllib.error import HTTPError
from backend import cloud_qwen as qwen

PUBLIC={'source_kind':'public_law','filename':'Public Act','source_reference':'Section 1','content':'Public fixture text','owner_id':'must-not-send'}
PRIVATE={'source_kind':'private_case','filename':'case.pdf','content':'Private fixture'}

class HostedTests(unittest.TestCase):
    def test_default_is_cloud_not_laptop(self):
        with patch.dict(os.environ,{},clear=True):
            self.assertEqual(qwen.provider(),'groq')
            self.assertFalse(qwen.configured())
            self.assertFalse(qwen.private_enabled())
    def test_default_privacy_guard(self):
        self.assertFalse(qwen.eligible('case-id',True,False,[PRIVATE],False))
        self.assertFalse(qwen.eligible('case-id',False,True,[PUBLIC],False))
        self.assertTrue(qwen.eligible(None,False,True,[],False))
        self.assertTrue(qwen.eligible(None,False,True,[PUBLIC],False))
        self.assertTrue(qwen.eligible(None,False,False,[],False))
        with self.assertRaises(qwen.HostedError):qwen.make_messages('Test',[PRIVATE],[],True,False)
        with self.assertRaises(qwen.HostedError):qwen.make_messages('Test',[],[{'question':'secret'}],False,False)
    @patch.object(qwen,'build_opener')
    def test_production_endpoint_prompt_and_model(self,opener):
        response=opener.return_value.open.return_value.__enter__.return_value
        response.read.return_value=b'{"choices":[{"message":{"content":"Public answer [S1]"}}]}'
        with patch.dict(os.environ,{'JC_AI_PROVIDER':'groq','GROQ_API_KEY':'gsk_fixture'},clear=True):
            self.assertEqual(qwen.generate('Test',[PUBLIC],[],False),'Public answer [S1]')
        req=opener.return_value.open.call_args.args[0]
        body=json.loads(req.data)
        self.assertEqual(req.full_url,qwen.ENDPOINT)
        self.assertEqual(req.get_header('Authorization'),'Bearer gsk_fixture')
        self.assertEqual(body['model'],qwen.MODEL)
        self.assertNotIn('owner_id',json.dumps(body))
        self.assertNotIn('gsk_fixture',json.dumps(body))
        self.assertIn('Public fixture text',json.dumps(body))
        self.assertFalse(body['stream'])
    def test_detailed_prompt_uses_bounded_evidence(self):
        source={**PUBLIC,'content':'A'*1799+'Z'+'NOT_SENT'}
        msgs=qwen.make_messages('Explain in detail',[source],[],False,False)
        self.assertIn('conditions, exceptions',msgs[0]['content'])
        self.assertIn('do not repeat the same answer verbatim',msgs[0]['content'])
        evidence=json.loads(msgs[1]['content'])['EVIDENCE'][0]['content']
        self.assertEqual(len(evidence),1800)
        self.assertTrue(evidence.endswith('Z'))
        self.assertNotIn('NOT_SENT',evidence)
    def test_general_fallback_prompt_covers_missing_and_mixed_evidence(self):
        for evidence in ([],[PUBLIC]):
            messages=qwen.make_messages('What is Article 191? What is cheque bounce?',evidence,[],False,False)
            system=messages[0]['content']
            self.assertIn('every distinct question or subquestion',system)
            self.assertIn('do not stop at saying no source was found',system)
            self.assertIn(qwen.GENERAL_INFORMATION_HEADING,system)
            self.assertIn('do not invent references',system)
            self.assertIn('Do not use [S] citations',system)
    def test_public_locator_has_no_pdf_page(self):
        source={**PUBLIC,'source_reference':'Section 201 · PDF page 53'}
        messages=qwen.make_messages('Test',[source],[],False,False)
        self.assertEqual(json.loads(messages[1]['content'])['EVIDENCE'][0]['locator'],'Section 201')
        self.assertEqual(source['source_reference'],'Section 201 · PDF page 53')
        self.assertIn('Start directly with the answer',messages[0]['content'])
    @patch.object(qwen,'build_opener')
    def test_private_requires_server_flag(self,opener):
        with patch.dict(os.environ,{'JC_AI_PROVIDER':'groq','GROQ_API_KEY':'gsk_fixture'},clear=True):
            with self.assertRaises(qwen.HostedError):qwen.generate('Test',[PRIVATE],[],True,True)
        opener.assert_not_called()
    @patch.object(qwen,'build_opener')
    def test_private_text_blocked_even_with_stale_server_flag(self,opener):
        with patch.dict(os.environ,{'JC_AI_PROVIDER':'groq','GROQ_API_KEY':'gsk_fixture','JC_GROQ_ALLOW_CASES':'1'},clear=True):
            self.assertFalse(qwen.private_enabled())
            self.assertFalse(qwen.eligible('case-id',True,False,[PRIVATE],True))
            with self.assertRaises(qwen.HostedError):qwen.generate('Test',[PRIVATE],[{'question':'prior','answer':'answer'}],True,True)
            with self.assertRaises(qwen.HostedError):qwen.make_messages('Test',[PRIVATE],[],False,False)
        opener.assert_not_called()
    @patch.object(qwen,'build_opener')
    def test_real_probe_uses_same_model_and_no_private_context(self,opener):
        response=opener.return_value.open.return_value.__enter__.return_value
        response.read.return_value=b'{"choices":[{"message":{"content":"READY"}}]}'
        with patch.dict(os.environ,{'GROQ_API_KEY':'gsk_fixture','JC_AI_PROVIDER':'groq'},clear=True):
            qwen.verify_inference()
            self.assertEqual(qwen.probe_status(),'verified')
        body=json.loads(opener.return_value.open.call_args.args[0].data)
        self.assertEqual(body['model'],qwen.MODEL)
        self.assertEqual(body['max_completion_tokens'],32)
        self.assertIn('Reply with READY.',json.dumps(body))
        self.assertNotIn('Private fixture',json.dumps(body))

    @patch.object(qwen,'build_opener')
    def test_bad_key_not_retried_or_logged(self,opener):
        opener.return_value.open.side_effect=HTTPError(qwen.ENDPOINT,401,'secret error body',None,None)
        with patch.dict(os.environ,{'GROQ_API_KEY':'gsk_fixture','JC_AI_PROVIDER':'groq'},clear=True):
            with self.assertLogs(qwen.LOG,level='WARNING') as logs:
                qwen.verify_inference()
            self.assertEqual(qwen.probe_status(),'invalid_key')
            self.assertNotIn('secret error body',str(logs.output))
            self.assertNotIn('gsk_fixture',str(logs.output))
        self.assertEqual(opener.return_value.open.call_count,1)

    @patch.object(qwen,'build_opener')
    @patch.object(qwen.time,'sleep')
    def test_transient_provider_failure_retries_once(self,sleep,opener):
        successful=MagicMock()
        successful.__enter__.return_value.read.return_value=b'{"choices":[{"message":{"content":"Hello"}}]}'
        opener.return_value.open.side_effect=[HTTPError(qwen.ENDPOINT,503,'unavailable',None,None), successful]
        with patch.dict(os.environ,{'GROQ_API_KEY':'gsk_fixture','JC_AI_PROVIDER':'groq'},clear=True):
            self.assertEqual(qwen.generate('Test',[],[],False),'Hello')
        self.assertEqual(opener.return_value.open.call_count,2)

    @patch.object(qwen,'build_opener')
    def test_truncated_response_retries_once_with_bounded_budget(self,opener):
        first=MagicMock()
        first.__enter__.return_value.read.return_value=b'{"choices":[{"message":{"content":"unfinished"},"finish_reason":"length"}]}'
        second=MagicMock()
        second.__enter__.return_value.read.return_value=b'{"choices":[{"message":{"content":"Complete"},"finish_reason":"stop"}]}'
        opener.return_value.open.side_effect=[first,second]
        with patch.dict(os.environ,{'GROQ_API_KEY':'gsk_fixture','JC_AI_PROVIDER':'groq'},clear=True):
            self.assertEqual(qwen.generate('Explain in detail',[],[],False),'Complete')
        requests=[json.loads(c.args[0].data) for c in opener.return_value.open.call_args_list]
        self.assertEqual(len(requests),2)
        self.assertGreater(requests[1]['max_completion_tokens'],requests[0]['max_completion_tokens'])
        self.assertLessEqual(requests[1]['max_completion_tokens'],3200)
        self.assertIn('Keep the answer complete',requests[1]['messages'][0]['content'])

    @patch.object(qwen,'build_opener')
    def test_rate_limit_sanitized_no_retry(self,opener):
        opener.return_value.open.side_effect=HTTPError(qwen.ENDPOINT,429,'private provider payload',None,None)
        with patch.dict(os.environ,{'GROQ_API_KEY':'gsk_fixture','JC_AI_PROVIDER':'groq'},clear=True):
            with self.assertRaisesRegex(qwen.HostedError,'rate_limited'):qwen.generate('Test',[],[],False)
        self.assertEqual(opener.return_value.open.call_count,1)

if __name__=='__main__':unittest.main()

