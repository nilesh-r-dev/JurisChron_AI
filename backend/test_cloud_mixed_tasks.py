import json
import unittest
from unittest.mock import patch
from uuid import UUID
from fastapi import BackgroundTasks
from backend import cloud_chat as chat
from backend import cloud_agent as agent,cloud_shared as shared
from backend.test_cloud_chat import Cursor,fake_db,A,ID

Q=r'\- Explain Article 21 in simple language. - Compare IPC Section 302 and the corresponding BNS provision. - Explain Indian traffic rules in Marathi. - Summarize my uploaded case in detail. - Where is my case weak, and which evidence is missing?'
UNMARKED=Q.removeprefix(r'\- ')
def public(act,n,text):
    return {'source_kind':'public_law','source_url':'https://indiacode.gov.in/example','source_id':act,'chunk_no':1,'filename':act,'source_reference':('Article' if act=='Constitution of India' else 'Section')+' '+n+' · India Code','content':text}
ARTICLE=public('Constitution of India','21','21. Protection of life and personal liberty.—No person shall be deprived of his life or personal liberty except according to procedure established by law.')
IPC=public('Indian Penal Code','302','302. Punishment for murder.—Whoever commits murder shall be punished with death, or \n1[imprisonment for life], and shall also be liable to fine.')
BNS=public('Bharatiya Nyaya Sanhita','103','103. Punishment for murder.—(1) Whoever commits murder shall be punished with death or imprisonment for life, and shall also be liable to fine.')
MV=public('Motor Vehicles Act','119','119. Duty to obey traffic signs.')
PRIVATE={'source_kind':'private_case','document_id':ID,'chunk_no':0,'filename':'fixture.docx','content':'Synthetic private claim.'}

class MixedTaskTest(unittest.TestCase):
    def test_five_flattened_bullets(self):
        items=agent.explicit_topics(Q)
        self.assertEqual(len(items),5)
        self.assertEqual(agent.explicit_topics(UNMARKED),items)
        self.assertEqual(agent.explicit_topics(UNMARKED.replace(' - ','\n')),items)
        self.assertEqual(agent.explicit_topics(UNMARKED.replace(' - ',' ')),items)
        self.assertEqual(agent.explicit_topics('Explain clause - payment terms.'),[])
        self.assertEqual(agent.explicit_topics('Compare IPC Section 302 - BNS Section 103.'),[])
        self.assertEqual(agent.explicit_topics('The contract was signed. Explain this excerpt.'),[])
        self.assertEqual(chat.mixed_tasks(UNMARKED,UUID(ID)),items)
        self.assertEqual(agent.explicit_topics('A court order dated 2025-01-05'),[])
        self.assertEqual(len(agent.explicit_topics('1. Explain Article 21\n2. Summarize my case')),2)
        self.assertFalse(chat.preparation.focused(items[-1]))
    def test_verified_comparison_and_marathi(self):
        self.assertEqual(shared.reference_topics('Compare IPC Section 302 and the corresponding BNS provision'),[('IPC','302'),('BNS','103')])
        self.assertIn('same basic punishment',shared.chat_answer('Compare IPC Section 302 and the corresponding BNS provision',[IPC,BNS]))
        self.assertNotIn('same basic punishment',shared.chat_answer('Compare IPC Section 302 and the corresponding BNS provision',[IPC]))
        self.assertIn('वाहतूक चिन्हे',shared.chat_answer('Explain Indian traffic rules in Marathi',[MV]))
    def test_mixed_turn_saved_once_no_hosted_processing(self):
        session={'id':UUID(ID),'case_id':UUID(ID),'title':'Case'}
        first=Cursor([session,[]])
        saved={'id':UUID(ID),'seq':1,'question':UNMARKED,'answer':'fixture','status':'retrieved','sources':[]}
        reserve=Cursor([session,[],{'n':0,'latest':0},None,{'n':0},saved])
        with patch.object(chat,'db',side_effect=[fake_db(first),fake_db(reserve)]),patch.object(chat.quality,'owned_case_records',return_value=[PRIVATE]) as owned,patch.object(chat.quality,'coverage',return_value=[]),patch.object(chat,'public_chat_sources',side_effect=[[ARTICLE],[IPC,BNS],[MV]]) as search,patch.object(chat.agent,'private_sources',return_value=[PRIVATE]),patch.object(chat.agent,'private_answer',return_value='Case summary [S1]'),patch.object(chat.preparation,'analyze',return_value=('Weakness and evidence checklist [S1]',[PRIVATE])),patch.object(chat.qwen,'generate') as generated,patch.object(chat.qwen,'eligible') as eligible:
            result=chat.ask(UUID(ID),chat.ChatInput(question=UNMARKED,use_ollama=True,allow_private_ai=True),BackgroundTasks(),('fixture',A,'fixture@example.invalid'))
        self.assertEqual(result.status_code,201)
        owned.assert_called_once_with(first,A,UUID(ID))
        self.assertEqual(search.call_count,3)
        generated.assert_not_called();eligible.assert_not_called()
        args=next(args for sql,args in reserve.calls if 'INSERT INTO jc_cloud.turns' in sql)
        self.assertEqual(args[4].count('\n## '),4)
        self.assertIn('Case summary [S5]',args[4])
        self.assertIn('Weakness and evidence checklist [S5]',args[4])
        self.assertEqual(len(json.loads(args[6])),5)
    def test_mixed_followup_never_sends_prior_composite_prompt(self):
        session={'id':UUID(ID),'case_id':None,'title':'General'}
        old={'seq':1,'question':UNMARKED,'status':'retrieved','sources':[]}
        first=Cursor([session,[old]])
        saved={'id':UUID(ID),'seq':2,'question':'explain more','answer':'fixture','status':'not_found','sources':[]}
        reserve=Cursor([session,[],{'n':1,'latest':1},None,{'n':0},saved])
        with patch.object(chat,'db',side_effect=[fake_db(first),fake_db(reserve)]),patch.object(chat.qwen,'eligible') as eligible,patch.object(chat.qwen,'generate') as generated:
            result=chat.ask(UUID(ID),chat.ChatInput(question='explain more',use_ollama=True),BackgroundTasks(),('fixture',A,'fixture@example.invalid'))
        eligible.assert_not_called();generated.assert_not_called()
        self.assertEqual(result.status_code,201)
        args=next(args for sql,args in reserve.calls if 'INSERT INTO jc_cloud.turns' in sql)
        self.assertIn('Which numbered question',args[4])
