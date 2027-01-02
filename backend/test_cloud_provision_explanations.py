"""Public-only citation recognition, explanation and API routing regressions."""
import os
import unittest
from unittest.mock import patch
from uuid import UUID
from backend import cloud_shared as shared, cloud_chat as chat
from backend.test_cloud_chat import Cursor, fake_db, A, ID
from backend import test_cloud_chat as fixtures
from backend.cloud_auth import verified_identity

ARTICLE='Constitution of India — Section Article 21 what is this'
QUESTIONS=[ARTICLE,'NSS, 2023 — Section 33','what is this NSS, 2023 — Section 3','NSS, 2023 — Section 35 what is this']
def source(act,number,content):
    title='Constitution of India' if act=='Constitution' else 'Bharatiya Nagarik Suraksha Sanhita, 2023'
    label='Article' if act=='Constitution' else 'Section'
    return {'source_kind':'public_law','filename':title,'source_url':'https://indiacode.gov.in/fixture',
            'source_reference':label+' '+number+' · India Code','source_id':act,'chunk_no':int(number),'content':content}
ROWS=[
    source('Constitution','21','21. Protection of life and personal liberty.—No person shall be deprived of his life or personal liberty except according to procedure established by law.'),
    source('BNSS','33','33. Public to give information of certain offences.\\n(1) Every person, aware of the commission of, or of the intention of any other person to commit, any offence punishable under any of the following sections of the Bharatiya Nyaya Sanhita, 2023, forthwith give information to the nearest Magistrate or police officer. (2) at any place out of India which would constitute an offence if committed in India.'),
    source('BNSS','3','3. Construction of references. (1) Unless the context otherwise requires, any reference in any law, to a Magistrate without any qualifying words, Magistrate of the first class or a Magistrate of the second class shall be construed as a reference to a Judicial Magistrate of the first class or Judicial Magistrate of the second class. (2) which involve the appreciation or shifting of evidence shall be exercisable by a Judicial Magistrate; administrative or executive in nature, such as, the granting of a licence, by an Executive Magistrate.'),
    source('BNSS','35','35. When police may arrest without warrant. (1) Any police officer may without an order from a Magistrate and without a warrant, arrest any person. (b) cognizable offence punishable with imprisonment which may extend to seven years. (i) the police officer has reason to believe (ii) the police officer is satisfied that such arrest is necessary— to prevent further offence, for proper investigation of the offence, to prevent such person from causing the evidence to disappear. The police officer shall record while making such arrest, his reasons in writing. The police officer shall record the reasons in writing for not making the arrest. (3) issue a notice directing the person to appear.')
]

class ProvisionTests(unittest.TestCase):
    def test_copied_labels_and_typo(self):
        for q,ref in zip(QUESTIONS,[('Constitution','21'),('BNSS','33'),('BNSS','3'),('BNSS','35')]):
            self.assertEqual(shared.exact_ref(q),ref)
            self.assertEqual(shared.reference_topics(q),[ref])
            self.assertFalse(chat.case_law.requested(q))
            self.assertFalse(chat.use_case_context(q,ID))
        for q in ('NSS Section 35','NSS, 2022 Section 35','IPC and NSS, 2023 Section 35','BNSS Article 35','Section 35'):
            self.assertIs(shared.exact_ref(q),False)
        self.assertEqual(shared.exact_ref('BNSS, 2023 — Section Section 35'),('BNSS','35'))

    def test_source_grounded_explanations_and_followups(self):
        for q,row,term in zip(QUESTIONS,ROWS,('Right to life','Duty to report','Construction of references','Arrest without a warrant')):
            with self.subTest(q=q):
                answer=shared.chat_answer(q,[row])
                detailed=shared.chat_answer(q,[row],followup='explain more')
                self.assertIn(term,answer)
                self.assertIn('[S1]',answer)
                self.assertNotIn('generated explanation is unavailable',answer)
                self.assertGreater(len(detailed),len(answer))
                if 'NSS' in q:self.assertIn('Interpreting',answer)
                self.assertEqual(chat.checked_answer('',[row],q,True,'explain more'),('retrieved',detailed))
        self.assertNotIn('reasonable excuse',shared.chat_answer(QUESTIONS[1],[ROWS[1]]))

    def test_no_explanation_for_wrong_or_private_evidence(self):
        for row in [dict(ROWS[0],source_kind='private_case'),dict(ROWS[0],source_reference='Article 22 · India Code'),dict(ROWS[0],filename='Indian Penal Code'),dict(ROWS[0],source_url='https://example.com/fake'),dict(ROWS[0],content='Article 21 is mentioned.')]:
            self.assertEqual(shared.plain_provision(ARTICLE,[row]),'')
        self.assertNotIn('Interpreting',shared.chat_answer(QUESTIONS[2],[]))
        self.assertFalse(shared.plain_provision('Quote Article 21 exact wording',[ROWS[0]]))

    def test_public_selected_case_followup_keeps_context_without_model(self):
        # Use real API route with fake database and no access to real documents.
        fixture=fixtures.ChatTest();fixture.setUp()
        fixture.app.dependency_overrides[verified_identity]=lambda:('fixture',A,'fixture@example.invalid')
        session={'id':UUID(ID),'case_id':UUID(ID),'title':'Case'}
        history=[{'question':ARTICLE,'seq':1,'status':'retrieved','sources':[ROWS[0]]}, {'question':'what','seq':2,'status':'retrieved','sources':[ROWS[0]]}]
        saved={'id':UUID(ID),'seq':3,'question':'explain more','answer':'','status':'retrieved','sources':[ROWS[0]]}
        first=Cursor([session,list(reversed(history))])
        reservation=Cursor([session,[],{'n':2,'latest':2},None,{'n':2},saved])
        with patch.dict(os.environ,{'JC_AI_PROVIDER':'groq','GROQ_API_KEY':'gsk_fixture'},clear=True), patch.object(chat,'db',side_effect=[fake_db(first),fake_db(reservation)]), patch.object(chat,'public_chat_sources',return_value=[ROWS[0]]) as search, patch.object(chat.qwen,'generate') as generate, patch.object(chat,'retrieve') as private:
            res=fixture.c.post('/api/member/chat/sessions/'+ID+'/turns',json={'question':'explain more','use_ollama':True})
        self.assertEqual(res.status_code,201,res.text)
        search.assert_called_once_with(first,ARTICLE,diagnostics={})
        generate.assert_not_called()
        private.assert_not_called()
        inserted=next(args for query,args in reservation.calls if 'INSERT INTO jc_cloud.turns' in query)
        self.assertIn('Example:',inserted[4])
        self.assertIn('Article 21',inserted[4])
        self.assertEqual(inserted[3],'explain more')

