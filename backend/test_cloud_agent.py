"""Agentic retrieval regressions: tools, budgets, evidence and privacy."""
import json
import unittest
from unittest.mock import patch
from uuid import UUID
from backend.test_cloud_chat import Cursor, fake_db, A, ID
from backend import cloud_agent as agent, cloud_qwen as qwen, cloud_chat as chat

def source(text, n=1, title='Public judgment', locator='PDF page 1', kind='public_judgment'):
    return {'source_kind':kind,'source_id':str(n),'chunk_no':n,'filename':title,
            'source_reference':locator,'source_url':'https://indiacode.gov.in/fixture','content':text}

class AgentTest(unittest.TestCase):
    def test_no_second_search_for_exact_or_mapped_legal_question(self):
        for question in ('Article 191','IPC Section 202','What is cheque bounce?','Section 99','What is IPC?','Ashok Kumar v. Raj Gupta'):
            with self.subTest(question=question):
                self.assertEqual(agent.public_options(question,[]),[])
    def test_covered_topic_skips_planner(self):
        src=source('A contract may contain a condition about termination.')
        with patch.object(qwen,'choose_research_actions') as choose:
            self.assertEqual(agent.refine_public('Explain contract termination',[src],choose,self.fail),[src])
            choose.assert_not_called()
    def test_complex_research_allows_model_to_decide_when_to_stop(self):
        q='Research contract termination in detail'
        src=source('A contract may contain a termination condition.')
        with patch.object(qwen,'choose_research_actions',return_value=[]) as choose:
            out=agent.refine_public(q,[src],choose,self.fail)
        choose.assert_called_once()
        self.assertEqual(out,[src])
    def test_agent_observes_then_uses_selected_public_tool(self):
        q='Explain legal remedies for delayed construction'
        row=source('Legal remedies for delayed construction are considered in the text.')
        options=agent.public_options(q,[])
        self.assertGreaterEqual(len(options),2)
        with patch.object(qwen,'choose_research_actions',return_value=[2]) as choose,patch('backend.cloud_shared.search',return_value=[row]) as search:
            out=agent.refine_public(q,[],choose,lambda query,mode:chat.shared.search(None,query,mode))
            choose.assert_called_once()
            search.assert_called_once_with(None,options[1]['query'],options[1]['mode'])
        self.assertEqual(out,[row])
    def test_agent_rejects_unapproved_irrelevant_duplicate_and_excess_actions(self):
        q='Explain legal remedies for delayed construction'
        base=source('Unrelated detail',7)
        valid=source('Legal remedies for delayed construction.',2)
        private=source('Legal remedies for delayed construction.',3,kind='private_case')
        badurl={**source('Legal remedies for delayed construction.',4),'source_url':'https://example.com'}
        with patch('backend.cloud_shared.search',return_value=[private,badurl,base,valid,valid]) as search:
            out=agent.refine_public(q,[base],lambda *_:[0,'1',True,1,1,2,3,99],lambda query,mode:chat.shared.search(None,query,mode))
            self.assertEqual(search.call_count,2)
        self.assertEqual(out,[base,valid])
    def test_private_data_never_passed_to_hosted_planner_or_repair(self):
        private=source('Confidential material.',kind='private_case')
        with patch.object(qwen,'_completion') as call:
            with self.assertRaises(qwen.HostedError):qwen.choose_research_actions('question',[private],[{'query':'x','mode':'law'}])
            with self.assertRaises(qwen.HostedError):qwen.repair_grounded_answer('question',[private])
            call.assert_not_called()
        with patch.object(qwen,'choose_research_actions') as choose:
            self.assertEqual(agent.refine_public('legal remedies',[private],choose,self.fail),[private])
            choose.assert_not_called()
    def test_model_plan_json_validated_without_arbitrary_tool_args(self):
        menu=[{'query':'legal remedies','mode':'law'},{'query':'legal remedies','mode':'judgment'}]
        with patch.object(qwen,'_completion',return_value='{"search_ids":[2]}') as call:
            self.assertEqual(qwen.choose_research_actions('legal remedies',[],menu),[2])
            payload=json.loads(call.call_args.args[0][1]['content'])
            self.assertEqual(payload['available_tools'][1]['tool'],'search_public_judgment')
        for malformed in ('{"search_ids":[9]}','{"search_ids":[true]}','{"search_ids":[1],"query":"private"}','{"search_ids":[1,2,1]}','not json'):
            with patch.object(qwen,'_completion',return_value=malformed):
                self.assertEqual(qwen.choose_research_actions('legal remedies',[],menu),[])
    def test_agent_recovers_from_empty_first_search(self):
        q='Explain legal remedies for delayed construction'
        row=source('Legal remedies for delayed construction.',2)
        trace={}
        with patch.object(qwen,'choose_research_actions',return_value=[1]),patch.object(chat.shared,'search',side_effect=[[],[row]]) as search:
            got=agent.refine_public(q,[],qwen.choose_research_actions,lambda query,mode:chat.shared.search(None,query,mode),trace)
        self.assertEqual(got,[row])
        self.assertEqual(search.call_count,2)
        self.assertEqual(trace['selected'],1)
        self.assertEqual(trace['executed'],2)
        self.assertEqual(trace['novel'],1)

    def test_agent_skips_redundant_second_action_after_success(self):
        question='Explain legal remedies for delayed commercial construction'
        row=source('Legal remedies for delayed commercial construction.',2)
        options=agent.public_options(question,[])
        self.assertGreaterEqual(len(options),3)
        trace={}
        with patch.object(chat.shared,'search',return_value=[row]) as search:
            got=agent.refine_public(question,[],lambda *_:[1,3],lambda query,mode:chat.shared.search(None,query,mode),trace)
        self.assertEqual(got,[row])
        search.assert_called_once()
        self.assertEqual(trace['stop'],'evidence_sufficient')

    def test_multi_topic_menu_preserves_each_question(self):
        question='Explain legal remedies for delayed construction? Explain contract termination? Explain court jurisdiction? Explain property dispute resolution?'
        options=agent.public_options(question,[])
        self.assertEqual(len(set(o['topic'] for o in options)),4)
        self.assertLessEqual(len(options),8)

    def test_research_filler_not_required_to_retrieve_sources(self):
        self.assertEqual(chat.shared.words('Research contract damages in detail'),['contract','damages'])
        self.assertTrue(agent.covered('Research contract damages in detail',[source('The contract specifies damages.')]))

    def test_startup_agent_probe_uses_actual_agent_tool_path(self):
        row=source('The contract specifies damages.')
        with patch.object(qwen,'configured',return_value=True),patch.object(qwen,'choose_research_actions',return_value=[1]) as choose,patch.object(chat.shared,'search',return_value=[row]) as search, self.assertLogs(qwen.LOG,level='INFO') as logs:
            qwen.verify_agent_inference(lambda query,mode:chat.shared.search(None,query,mode))
        choose.assert_called_once()
        search.assert_called_once()
        self.assertIn('PASS: Agentic RAG live public search verified',str(logs.output))

    def test_planner_rate_limit_does_not_repeat_provider_call(self):
        question='Explain legal remedies for delayed construction'
        saved={'id':UUID(ID),'seq':1,'question':question,'answer':'','status':'running:fixture','sources':[]}
        result={**saved,'status':'unavailable','answer':'AI usage limit reached. Please try again later.'}
        finish=Cursor([result])
        with patch.object(chat,'db',return_value=fake_db(finish)),patch.object(qwen,'choose_research_actions',side_effect=qwen.HostedError('rate_limited')),patch.object(qwen,'generate') as generate:
            chat.complete_hosted(('fixture',A,'fixture@example.invalid'),A,UUID(ID),saved,'running:fixture',question,[],question,True)
        generate.assert_not_called()
        self.assertIn('usage limit',finish.calls[0][1][1])

    def test_primary_requested_provision_must_be_cited(self):
        primary=source('The provision describes an obligation.',1,'Indian Penal Code','Section 202 · India Code', 'public_law')
        secondary=source('Repeal and savings.',2,'Bharatiya Nyaya Sanhita','Section 358 · India Code','public_law')
        self.assertTrue(agent.primary_citation_missing('IPC Section 202','Answer [S2]',[primary,secondary]))
        self.assertFalse(agent.primary_citation_missing('IPC Section 202','Answer [S1] [S2]',[primary,secondary]))
        self.assertFalse(agent.primary_citation_missing('IPC Section 202','Answer [S1]',[secondary]))
    def test_private_multipart_and_refinement_stay_bounded(self):
        def row(n,body):return {'document_id':'own-doc','chunk_no':n,'page_no':n,'content':body,'source_kind':'private_case'}
        rows=[row(1,'The defendant delivered the machine.'),row(2,'The buyer paid INR 1000.')]
        got=agent.private_sources(rows,'When was delivery? What amount was paid?')
        self.assertEqual({r['chunk_no'] for r in got},{1,2})
        self.assertIn('What amount was paid?',agent.private_answer('When was delivery? What amount was paid?',got,'When was delivery? What amount was paid?'))
        got=agent.private_sources(rows,'What about delivery?')
        self.assertTrue(any('delivered' in r['content'] for r in got))
    def test_exact_private_date_does_not_relax_to_unrelated_event(self):
        rows=[{'document_id':'own','chunk_no':1,'page_no':1,'content':'Payment was received on 10 March 2024.','source_kind':'private_case'}]
        self.assertEqual(agent.private_sources(rows,'What happened on 11 March 2024?'),[])

    def test_hosted_agent_executes_validated_tool_and_saves_new_sources(self):
        q='Explain legal remedies for delayed construction'
        row=source('Legal remedies for delayed construction are considered in the text.')
        sess={'id':UUID(ID),'case_id':None,'title':'fixture'}
        research=Cursor([sess])
        saved={'id':UUID(ID),'seq':1,'question':q,'answer':'','status':'running:fixture','sources':[]}
        result={**saved,'status':'draft','answer':'Legal remedies [S1].','sources':[row]}
        finish=Cursor([result])
        with patch.object(chat,'db',side_effect=[fake_db(research),fake_db(finish)]), \
             patch.object(qwen,'choose_research_actions',return_value=[1]) as choose, \
             patch.object(chat.shared,'search',return_value=[row]) as search, \
             patch.object(qwen,'generate',return_value=result['answer']) as generate, \
             patch.object(qwen,'repair_grounded_answer') as repair:
            got=chat.complete_hosted(('fixture',A,'fixture@example.invalid'),A,UUID(ID),saved,'running:fixture',q,[],q,True)
        self.assertEqual(got['answer'],result['answer'])
        choose.assert_called_once();search.assert_called_once()
        generate.assert_called_once_with(q,[row],[],False,False)
        repair.assert_not_called()
        self.assertIn('owner_id=%s',research.calls[0][0])
        self.assertEqual(json.loads(finish.calls[0][1][2]),[row])

    def test_invalid_citation_gets_only_one_repair_and_verified_result(self):
        q='IPC Section 202'
        row=source('The provision describes an obligation.',1,'Indian Penal Code','Section 202 · India Code','public_law')
        saved={'id':UUID(ID),'seq':1,'question':q,'answer':'','status':'running:fixture','sources':[row]}
        done={**saved,'status':'draft','answer':'The provision describes an obligation [S1].'}
        finish=Cursor([done])
        with patch.object(chat,'db',return_value=fake_db(finish)), \
             patch.object(qwen,'choose_research_actions') as choose, \
             patch.object(qwen,'generate',return_value='Wrong citation [S99].'), \
             patch.object(qwen,'repair_grounded_answer',return_value=done['answer']) as repair:
            answer=chat.complete_hosted(('fixture',A,'fixture@example.invalid'),A,UUID(ID),saved,'running:fixture',q,[row],q,True)
        choose.assert_not_called()
        repair.assert_called_once_with(q,[row])
        self.assertEqual(answer['answer'],done['answer'])
        self.assertEqual(finish.calls[0][1][0],'draft')

if __name__=='__main__':unittest.main()
