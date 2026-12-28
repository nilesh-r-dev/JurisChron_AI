"""Regressions for actual indexing patterns; fixtures are synthetic except
provision identifiers. No calls to a model, private workspace, or network."""
import unittest
import os
from unittest.mock import patch
from uuid import UUID
from backend import cloud_shared as s, cloud_chat as chat, cloud_knowledge as k
from backend.test_cloud_shared import Cursor, row
from backend.test_cloud_chat import Cursor as RouteCursor, fake_db, A, ID
from backend.cloud_auth import verified_identity
from fastapi import FastAPI
from fastapi.testclient import TestClient

def law(act, number, body, page=12):
    return dict(row(), filename=act, source_reference=f'Section {number} · PDF page {page}',
                source_kind='public_law',content=body)

class AnswerAuditTest(unittest.TestCase):
    def test_lists_comparisons_and_ambiguous_refs(self):
        queries={
            'Articles 14, 19 and 21':[('Constitution','14'),('Constitution','19'),('Constitution','21')],
            'Compare IPC 302 vs BNS 103':[('IPC','302'),('BNS','103')],
            'Compare IEA Section 65B and BSA Section 63':[('IEA','65B'),('BSA','63')],
            'Compare IT Act Section 66 and 67':[('ITAct','66'),('ITAct','67')],
            'Section 14 and 21':[],
        }
        for q,expected in queries.items():
            self.assertEqual(s.reference_topics(q),expected,q)
            with patch.object(chat.shared,'search',return_value=[]) as search:
                chat.public_chat_sources(None,q)
                self.assertEqual([s.exact_ref(x.args[1]) for x in search.call_args_list],expected)
    def test_subquestions_by_and_and_semicolon(self):
        self.assertEqual(chat.chat_topics('What is Article 21 and what is cheque bounce; explain traffic rules'),
            ['What is Article 21','what is cheque bounce','explain traffic rules'])
    def test_named_judgment_retrieves_opening_and_conclusion(self):
        opening=dict(row(),source_type='judgment',filename='Example Alpha v. Example Beta',
            source_reference='PDF page 1',content='The parties and the issue appear here.',first_rank=1,last_rank=8)
        closing=dict(opening,source_reference='PDF page 8',content='The Court therefore disposes of the appeal.',first_rank=8,last_rank=1)
        c=Cursor([opening,closing])
        q='Explain Example Alpha v. Example Beta judgment'
        self.assertTrue(s.is_legal(q))
        got=s.search(c,q)
        self.assertEqual([r['page_no'] for r in got],[1,8])
        self.assertIn('disposes',got[1]['content'])
        self.assertTrue(all(r['source_kind']=='public_judgment' for r in got))
        self.assertIn("s.source_type='judgment'",c.calls[0][0])
        self.assertIn('last_rank<=3',c.calls[0][0])
    def test_pdf_spacing_and_table_of_contents(self):
        toc='SECTIONS\n13. Certificate of marriage.\n14. Some unrelated provision shall apply.\n'
        real='11\n 13 . Certificate of marriage .― ( 1 ) The officer shall enter the certificate.\n 14 . Separate provision.―No other rule applies.'
        self.assertEqual(s.provision_slice(toc,'13'),(None,None))
        text,end=s.provision_slice(real,'13')
        self.assertIn('shall enter',text)
        self.assertNotIn('Separate provision',text)
        self.assertIsNotNone(end)
    def test_continuation_stops_at_next_heading(self):
        fixture=dict(row(),source_reference='PDF page 5',content='5. Synthetic limitation rule.—An applicant may apply if an exception is established.',
            next_content='6\nProvided that the court must consider the stated exception.\n6. Another provision.—Different legal rule applies.')
        result=s.unlabelled_provision(Cursor([fixture]),'LimitationAct','5')
        self.assertEqual(len(result),2)
        self.assertEqual(result[1]['source_reference'],'Section 5 · PDF page 6')
        self.assertNotIn('Different legal rule',result[1]['content'])
        self.assertNotIn('next_content',result[0])
    def test_fused_footnote_requires_explicit_corroboration(self):
        body='266A. [Synthetic old provision]– Omitted by a synthetic amendment.\n66B. Separate rule.—The rule applies.\n2. Section 66A has been struck down in a synthetic fixture.'
        self.assertIsNone(s.provision_slice(body,'266A')[0])
        self.assertIn('struck down',s.provision_slice(body,'66A')[0])
        self.assertIsNone(s.provision_slice(body.split('\n2.')[0],'66A')[0])
        self.assertTrue(s.corrupted_label({'content':body},'266A'))
    def test_blank_chunk_and_mapped_provision_fairness(self):
        source=lambda n,text:dict(row(),filename='Motor Vehicles Act',source_reference=f'Section {n} · PDF page 5',content=text)
        rows=[source('112','112. Speed limits.—A synthetic rule.'),source('112','5\n'),source('119','119. Signs.—A synthetic rule.')]
        class C(Cursor):
            def fetchall(self):
                if len(self.calls)==1:return rows
                if self.calls[-1][1][0]=='MotorVehiclesAct.pdf':
                    return []
                return []
        c=C()
        got=s.search(c,'what are traffic rules')
        self.assertEqual(len(got),2)
        self.assertEqual([r['source_reference'] for r in got],[rows[0]['source_reference'],rows[2]['source_reference']])
        self.assertGreater(len(c.calls),1)
    def test_repeal_context_for_evidence_law(self):
        source=law('Indian Evidence Act','65B','65B. A synthetic historic rule.')
        repeal=law('Bharatiya Sakshya Adhiniyam','170','170. Repeal and savings.—The Indian Evidence Act, 1872 (1 of 1872) is hereby repealed.')
        self.assertIn('[S2]',s.repeal_notice('IEA Section 65B',[source,repeal]))
        status,answer,_=chat.hosted_checked_answer('The earlier evidence rule is described here. [S1]',[source,repeal],'IEA Section 65B',True)
        self.assertEqual(status,'draft')
        self.assertIn('repealed',answer)
        self.assertIn('[S2]',answer)
    def test_omission_not_presented_as_operating(self):
        src=law('Information Technology Act','66A','66A. [Synthetic earlier rule]–\nOmitted by a synthetic amendment.\n2. Section 66A has been struck down in a synthetic fixture.')
        status,text,_=chat.hosted_checked_answer('The provision applies today. [S1]',[src],'IT Act Section 66A',True)
        self.assertEqual(status,'retrieved')
        self.assertIn('marked omitted',text)
        self.assertNotIn('applies today',text)
    def test_raw_duplicate_output_and_feedback_cache(self):
        para=('The synthetic statute describes a particular requirement and explains the scope of the specified rule in this sample. '*8)
        src=law('Synthetic Act','5',para)
        answer='PDF page 12\n'+para+' [S1]'
        self.assertEqual(chat.checked_answer(answer,[src],'Explain the rule',False)[0],'retrieved')
        self.assertEqual(chat.checked_answer(answer,[src],'Quote the section verbatim',False)[0],'draft')
        cached={'answer':answer,'status':'draft','rating':'up','sources':[src]}
        self.assertIsNone(k.reusable(RouteCursor([cached]),A,'Explain the rule',[src],True))
        self.assertNotIn('PDF page',s.clean_generated('PDF page 12\nA readable explanation.'))
    def test_ambiguity_asks_without_calling_model(self):
        app=FastAPI();app.include_router(chat.router)
        app.dependency_overrides[verified_identity]=lambda:('fixture',A,'fixture@example.invalid')
        session={'id':UUID(ID),'case_id':None,'title':'New conversation'}
        q='What is Section 99?'
        saved={'id':UUID(ID),'seq':1,'question':q,'answer':'Which Act do you mean?','status':'not_found','sources':[]}
        first=RouteCursor([session,[]])
        reserve=RouteCursor([session,[],{'n':0,'latest':0},None,{'n':0},saved])
        with patch.dict(os.environ,{'JC_AI_PROVIDER':'groq','GROQ_API_KEY':'gsk_fixture'},clear=True),patch.object(chat,'db',side_effect=[fake_db(first),fake_db(reserve)]),patch.object(chat.qwen,'generate') as generate:
            result=TestClient(app).post('/api/member/chat/sessions/'+ID+'/turns',json={'question':q,'use_ollama':True})
        self.assertEqual(result.status_code,201,result.text)
        generate.assert_not_called()
        inserted=next(args for sql,args in reserve.calls if 'INSERT INTO jc_cloud.turns' in sql)
        self.assertIn('Which Act',inserted[4])
    def test_ocr_targeted_question_no_full_dump(self):
        sources=[dict(content='Invoice reference 12345.\nUnrelated private details that should not be repeated.',filename='scan.png')]
        got=chat.image_answer(sources,'What invoice reference is in this image?')
        self.assertIn('12345',got)
        self.assertNotIn('Unrelated private details',got)
        got=chat.image_answer(sources,'Transcribe all text in the image')
        self.assertIn('Unrelated private details',got)

if __name__=='__main__':unittest.main()
