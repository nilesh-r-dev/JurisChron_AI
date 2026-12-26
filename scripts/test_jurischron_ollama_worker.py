import json
import unittest
from unittest.mock import patch
from subprocess import CompletedProcess
from scripts import jurischron_ollama_worker as worker

class WorkerTests(unittest.TestCase):
    @patch.object(worker.subprocess,'run')
    def test_docker_tags_private(self,run):
        run.return_value=CompletedProcess([],0,'{"models":[{"name":"jurischron-general:v3"}]}','')
        self.assertEqual(worker.ollama_call('/api/tags',docker=True)['models'][0]['name'],worker.DEFAULT_MODEL)
        args,kwargs=run.call_args
        self.assertEqual(args[0][:6],['docker','compose','exec','-T','backend','python'])
        self.assertEqual(json.loads(kwargs['input'])['path'],'/api/tags')
        self.assertNotIn('Authorization',kwargs['input'])
        self.assertNotIn('token',kwargs['input'])
    @patch.object(worker.subprocess,'run')
    def test_generation_preserves_model_and_prompt(self,run):
        run.return_value=CompletedProcess([],0,'{"message":{"content":"A source-linked answer [S1]."}}','')
        job={'case_context':True,'history':[],'sources':[{'ref':'S1','content':'Fixture'}],'question':'Test question'}
        self.assertEqual(worker.generate(job,worker.DEFAULT_MODEL,docker=True),'A source-linked answer [S1].')
        req=json.loads(run.call_args.kwargs['input'])
        self.assertEqual(req['body']['model'],worker.DEFAULT_MODEL)
        self.assertEqual(req['path'],'/api/chat')
        self.assertIn('Test question',req['body']['messages'][1]['content'])
    def test_unsupported_path(self):
        with self.assertRaises(ValueError):worker.ollama_call('/api/pull',docker=True)
    @patch.object(worker.subprocess,'run',return_value=CompletedProcess([],1,'','private error'))
    def test_error_sanitized(self,run):
        with self.assertRaisesRegex(RuntimeError,'Docker Ollama bridge unavailable'):
            worker.ollama_call('/api/tags',docker=True)
    @patch.object(worker,'call',return_value={'models':[]})
    def test_legacy_loopback(self,call):
        self.assertEqual(worker.ollama_call('/api/tags'),{'models':[]})
        call.assert_called_once_with(worker.OLLAMA+'/api/tags',None,timeout=30)
