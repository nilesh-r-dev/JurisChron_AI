import unittest
from backend import cloud_shared as shared

class Cursor:
    def __init__(self,rows=()):self.rows=rows;self.calls=[]
    def execute(self,q,p):self.calls.append((q,p))
    def fetchall(self):return self.rows

def row(url='https://legislative.gov.in/fixture.pdf'):
    return dict(source_id='test-id',filename='Constitution of India',source_url=url,source_type='law',
                chunk_no=0,source_reference='Article 191 · PDF page 3',content='A synthetic fixture.')

class SharedTests(unittest.TestCase):
    def test_exact_reference(self):
        for q,ref in [('What is Article 191?',('Constitution','191')),('IPC 201',('IPC','201')),('Section 302 IPC',('IPC','302')),('Section 201 of the Indian Penal Code',('IPC','201'))]:
            self.assertEqual(shared.exact_ref(q),ref,q)
        self.assertIs(shared.exact_ref('Section 99'),False)
        self.assertIs(shared.exact_ref('Article 21 and Article 191'),False)
    def test_filter_and_citation(self):
        c=Cursor([row(),row('https://evil.test')])
        s=shared.search(c,'Article 191')
        self.assertEqual(len(s),1)
        self.assertEqual(s[0]['page_no'],3)
        self.assertEqual(s[0]['source_kind'],'public_law')
        self.assertNotIn('document_id',s[0])
        sql,args=c.calls[0]
        self.assertIn("s.status='published'",sql)
        self.assertIn("s.published_at IS NOT NULL",sql)
        self.assertIn("workspace_admins",sql)
        self.assertIn("studio_metadata->>'kind'='public_index'",sql)
        self.assertNotIn("document_chunks",sql)
        self.assertEqual(args,('Constitution.pdf','Article 191 · PDF page %'))
    def test_no_guessed_section(self):
        c=Cursor([row()])
        self.assertEqual(shared.search(c,'Section 99'),[])
        self.assertFalse(c.calls)
    def test_act_overview(self):
        for q in ('what is ipc','IPC full form','explain indian penal code'):
            self.assertEqual(shared.overview_act(q),'IPC')
        self.assertIsNone(shared.overview_act('IPC Section 203'))
        self.assertIsNone(shared.overview_act('IPC murder punishment'))
        ipc=dict(row(),filename='Indian Penal Code',source_reference='PDF page 1',content='THE INDIAN PENAL CODE — Punishments.')
        bns=dict(row(),filename='Bharatiya Nyaya Sanhita',source_reference='Section 358 · PDF page 110',content='The Indian Penal Code (45 of 1860) is hereby repealed.')
        c=Cursor([ipc,bns])
        sources=shared.search(c,'what is ipc')
        sql,args=c.calls[0]
        self.assertIn("s.status='published'",sql)
        self.assertIn("Section 358",sql)
        self.assertEqual(args,('IPC.pdf','IPC.pdf'))
        self.assertIn('IPC stands for the Indian Penal Code',shared.answer('what is ipc',sources))
        self.assertIn('[S2]',shared.answer('what is ipc',sources))
    def test_judgment_mode(self):
        c=Cursor()
        shared.search(c,'cheque dishonour','judgment')
        self.assertIn('judgment',c.calls[0][1])
    def test_followup(self):
        self.assertIn('Article 191',shared.question_context('explain in simple way',[{'question':'What is Article 191?'}]))
    def test_new_general_question_does_not_reuse_legal_topic(self):
        self.assertEqual(shared.question_context('Why is the sky blue?',[{'question':'What is Article 191?'}]),'Why is the sky blue?')
        self.assertEqual(shared.question_context('explain in simple way',[{'question':'Article 191'},{'question':'Why is the sky blue?'}]),'explain in simple way')
    def test_ipc_specific_adds_only_available_repeal_source(self):
        ipc=dict(row(),filename='Indian Penal Code',source_reference='Section 202 · PDF page 53')
        bns=dict(row(),filename='Bharatiya Nyaya Sanhita',source_reference='Section 358 · PDF page 110')
        class TwoQueries(Cursor):
            def fetchall(self):return [ipc] if len(self.calls)==1 else [bns]
        c=TwoQueries();sources=shared.search(c,'IPC Section 202')
        self.assertEqual([x['filename'] for x in sources],['Indian Penal Code','Bharatiya Nyaya Sanhita'])
        self.assertEqual(c.calls[1][1],('BNS.pdf','Section 358 · PDF page %'))
    def test_new_topic_scope_and_natural_language(self):
        q='What are traffic rules in India?'
        self.assertTrue(shared.is_legal(q))
        c=Cursor()
        shared.search(c,q)
        self.assertEqual(c.calls[0][1][0],'MotorVehiclesAct.pdf')
        self.assertIn('Section 119 · PDF page %',c.calls[0][1][1])
        self.assertIn("s.status='published'",c.calls[0][0])
        self.assertNotIn('document_chunks',c.calls[0][0])
        self.assertTrue(shared.is_legal('what is cheque bounce'))
        self.assertEqual(shared.topic('What is cheque bounce punishment?'),('NegotiableInstrumentsAct',('138',)))
        self.assertEqual(shared.exact_ref('Motor Vehicles Act Section 119'),('MotorVehiclesAct','119'))
        self.assertIsNone(shared.topic('Motor Vehicles Act Section 999 traffic rules'))
    def test_verified_page_fallback_for_unlabelled_ni_section(self):
        fixture=dict(row(),filename='Negotiable Instruments Act',source_reference='PDF page 28',
                     content='Page header\n138. Dishonour of cheque for insufficiency. — Synthetic fixture.\n139. Different provision.')
        class Unlabelled(Cursor):
            def fetchall(self):return [] if len(self.calls)==1 else [fixture]
        c=Unlabelled()
        got=shared.search(c,'what is cheque bounce punishment')
        self.assertEqual(len(got),1)
        self.assertNotIn('Page header',got[0]['content'])
        self.assertNotIn('Different provision',got[0]['content'])
        self.assertEqual(got[0]['source_reference'],'PDF page 28')
        self.assertIn("k.locator='PDF page 28'",c.calls[-1][0])
        self.assertIn("s.status='published'",c.calls[-1][0])
    def test_contract_topic_retrieves_actual_compensation_provisions(self):
        self.assertEqual(shared.topic('breach of contract damages remedies'),('ContractAct',('73','74','75')))
    def test_semantic_question_words(self):
        self.assertEqual(shared.words('Explain in detail fundamental rights with examples please'),['fundamental','rights'])
        self.assertFalse(shared.is_legal('why is the sky blue?'))
        self.assertEqual(shared.question_context('explain in detail',[{'question':'what is traffic rules'}]),'what is traffic rules')
    def test_partial_match_requires_majority_and_approved_public_access(self):
        c=Cursor()
        shared.search(c,'breach contract damages remedy')
        self.assertEqual(len(c.calls),2)
        statement,args=c.calls[-1]
        self.assertIn("s.studio_metadata->>'kind'='public_index'",statement)
        self.assertIn('workspace_admins',statement)
        self.assertIn("numnode",statement)
        self.assertEqual(args[2],3)
        c=Cursor();shared.search(c,'Article 999')
        self.assertEqual(len(c.calls),2)
        self.assertIn('k.content ~*',c.calls[-1][0])
        self.assertEqual(c.calls[-1][1][0],'Constitution.pdf')
    def test_unlabelled_article_370_uses_main_text_and_operative_declaration(self):
        original=dict(row(),chunk_no=261,source_reference='PDF page 262',content=(
            '231 THE CONSTITUTION OF INDIA\n(Part XXI. Temporary provisions)\n\uf02a\uf02a1[370. Temporary provisions with respect to the State of Jammu and Kashmir.—(1) Notwithstanding anything in this Constitution, Parliament may exercise specified powers.\n371. A separate article.'))
        contents=dict(row(),chunk_no=27,source_reference='PDF page 28',content='ARTICLES\nContents\n370. Temporary provisions with respect to the State of Jammu and Kashmir — shall not contain the operative rule.')
        unrelated=dict(row(),chunk_no=401,source_reference='PDF page 402',content='APPENDIX III\n“370. An appendix quotation shall not be treated as an original article.”')
        declaration=dict(row(),chunk_no=401,source_reference='PDF page 402',content=(
            'APPENDIX III\nDECLARATION UNDER ARTICLE 370(3) OF THE CONSTITUTION\nC.O. 273\n'
            'In exercise of the powers conferred by clause (3) of article 370, as from the 6th August, 2019, all clauses of the said article 370 shall cease to be operative except the following. '
            'All provisions of this Constitution, as amended from time to time, without any modifications or exceptions, shall apply to the State of Jammu and Kashmir.'))
        class Unlabelled(Cursor):
            def fetchall(self):return {1:[],2:[contents,original,unrelated],3:[declaration]}[len(self.calls)]
        c=Unlabelled()
        sources=shared.search(c,'What is article 370')
        self.assertEqual([x['chunk_no'] for x in sources],[261,401])
        self.assertEqual(sources[0]['source_reference'],'Article 370 · PDF page 262')
        self.assertNotIn('231 THE CONSTITUTION',sources[0]['content'])
        self.assertNotIn('371. A separate article',sources[0]['content'])
        self.assertIn('Declaration C.O. 273',sources[1]['source_reference'])
        for sql,args in c.calls:
            self.assertIn("s.status='published'",sql)
            self.assertIn("workspace_admins",sql)
            self.assertIn("public_index",sql)
        result=shared.chat_answer('What is article 370',sources)
        self.assertIn('6 August 2019',result)
        self.assertIn('special constitutional arrangement',result)
        self.assertIn('[S1]',result)
        self.assertIn('[S2]',result)
        self.assertNotIn('APPENDIX',result)
        self.assertNotIn('PDF page',result)

    def test_unlabelled_provision_rejects_other_number_contents_and_unrelated_mentions(self):
        rows=[dict(row(),source_reference='PDF page 11',content='Contents\n21. Provision shall be read with all other laws. '+('fixture '*40)),
              dict(row(),source_reference='PDF page 12',content='121. Another provision shall apply in synthetic conditions. '+('fixture '*40)),
              dict(row(),source_reference='PDF page 13',content='Article 21 is mentioned but this shall not be the provision. '+('fixture '*40))]
        self.assertEqual(shared.unlabelled_provision(Cursor(rows),'Constitution','21'),[])
    def test_chat_source_fallback_is_bounded_and_cited(self):
        sources=[dict(row(),source_kind='public_law',content=('THE CONSTITUTION OF INDIA\n'+('A synthetic provision shall apply to all eligible parties. '*40))) for _ in range(8)]
        result=shared.chat_answer('Article 191',sources)
        self.assertIn('Key source points',result)
        self.assertNotIn('THE CONSTITUTION OF INDIA',result)
        self.assertNotIn('PDF page',result)
        self.assertNotIn('[S4]',result)
        self.assertLess(len(result),1600)
    def test_fallback(self):
        c=Cursor([row()])
        a=shared.answer('Article 191',shared.search(c,'Article 191'))
        self.assertIn('[S1]',a)
        self.assertIn('amendments',a)
        self.assertIn('Constitution of India — Article 191:',a)
        self.assertNotIn('PDF page 3',a)
        sources=shared.search(c,'Article 191')
        self.assertEqual(sources[0]['source_reference'],'Article 191 · PDF page 3')
        self.assertEqual(sources[0]['page_no'],3)
        self.assertEqual(sources[0]['source_url'],'https://legislative.gov.in/fixture.pdf')
    def test_page_only_citation_and_verbatim_excerpt(self):
        source=dict(row(),filename='Judgment fixture',source_reference='PDF page 110',content='Text mentioning PDF page 110.')
        answer=shared.answer('Article 191',[source])
        self.assertIn('**Judgment fixture:**',answer)
        self.assertIn('Text mentioning PDF page 110.',answer)
        self.assertNotIn('approved public library',shared.answer('Article 999',[]))
        self.assertEqual(shared.public_locator('Section 201 · PDF page 53'),'Section 201')
        self.assertEqual(shared.public_locator('Paragraph 15'),'Paragraph 15')
if __name__=='__main__':unittest.main()

