"""Synthetic role, typo, source grounding and action-plan regressions."""
import re
import unittest
from backend import cloud_case_party as party, cloud_case_preparation as prep
from backend.test_cloud_case_narrative import row, ROWS

class ContractPreparationTest(unittest.TestCase):
    def setUp(self):
        # Variation of the shuffled synthetic contract dossier with a
        # company label and explicit side-specific court directions.
        self.rows=[{**r} for r in ROWS]
        self.rows[5]['content']=self.rows[5]['content'].replace('Example Food Ltd.', 'Example Horizon Foods Private Limited').replace('Sample Packaging Ltd.', 'Sample Packaging Private Limited')
        self.rows[0]['content']=self.rows[0]['content'].replace('Both parties shall produce','The plaintiff shall file the complete bank debit record and original repair and rental invoices.\nThe defendant shall produce the dispatch and technician records.\nNeither party shall materially alter the machine while inspection is pending.\nBoth parties shall produce')
        self.inventory=[{'document_id':'sample','filename':'synthetic.pdf','index_status':'ready','chunks':len(self.rows)}]
        self.q='Example Horizon Foods Private Limited this is an me so tell me what i need to do for win case and which documents are required'
    def test_exact_reported_wording_and_company_suffix(self):
        self.assertTrue(prep.requested(self.q))
        ref=party.stated_reference(self.q)
        self.assertEqual(ref.name,'Example Horizon Foods Private Limited')
        for q in [self.q,'Example Horizon Foods Pvt. Ltd. this is my company','My company is Example Horizon Foods Private Limited, what should I do?']:
            a,s=prep.analyze(q,self.rows,self.inventory)
            self.assertIn('Your stated role:** Plaintiff',a)
            self.assertIn('not as verification of identity',a)
            self.assertNotIn('I will show both sides',a)
            self.assertTrue(s)
    def test_document_specific_action_plan_and_latest_order(self):
        a,s=prep.analyze(self.q,self.rows,self.inventory)
        for fragment in ('Required from your side','The plaintiff shall file the complete bank debit record','24 August 2025','02 September 2025','10 February 2025','orally agreed','28 per minute','11 failed seals','7,68,000','6,30,500','Documents to prepare','opposing side','No outcome is guaranteed'):
            self.assertIn(fragment,a)
        self.assertLessEqual(len(s),16)
        self.assertTrue(all(1<=int(n)<=len(s) for n in re.findall(r'\[S(\d+)\]',a)))
        self.assertNotIn('I will show both sides',a)
        self.assertNotIn('guaranteed win',a)
    def test_defendant_action_and_role_followup(self):
        a,_=prep.analyze('Sample Packaging Private Limited this is our company. Which documents are required?',self.rows,self.inventory)
        self.assertIn('Your stated role:** Defendant',a)
        self.assertIn('Required from your side:** The defendant shall produce',a)
        self.assertIn('Establish which payment conditions were satisfied',a)
        hist=[{'question':self.q}]
        a,_=prep.analyze('Which documents should I collect?',self.rows,self.inventory,hist)
        self.assertIn('Your stated role:** Plaintiff',a)
        self.assertIn('Required from your side:** The plaintiff shall file',a)
    def test_advanced_modes_priorities_and_grounded_support(self):
        a,s=prep.analyze(self.q,self.rows,self.inventory)
        self.assertIn('High priority',a)
        self.assertIn('Evidence that may help your side',a)
        self.assertIn('not a prediction of winning or losing',a)
        history=[{'question':self.q}]
        for q,heading in [
            ('Which documents should I collect?','Required evidence and document checklist'),
            ('What questions should I ask the witness?','Questions to review with your lawyer'),
            ('What are the opposing arguments?','Opposing arguments and evidence-based responses'),
            ('Explain in simple language','Case preparation in simple language')]:
            self.assertTrue(prep.continued(q,history),q)
            answer,sources=prep.analyze(q,self.rows,self.inventory,history)
            self.assertIn(heading,answer)
            self.assertNotEqual(a,answer)
            self.assertTrue(all(1<=int(n)<=len(sources) for n in re.findall(r'\[S(\d+)\]',answer)))
            self.assertTrue(sources)
            if 'documents' in q:self.assertLess(len(answer),len(a))
            if 'simple' in q:self.assertLess(len(answer),len(a))
    def test_partial_or_unrelated_company_does_not_assign_side(self):
        for q in ('Example Horizon this is an me. Which documents are required?','Different Horizon Foods Private Limited this is an me. Which documents are required?'):
            a,_=prep.analyze(q,self.rows,self.inventory)
            self.assertIn('Clarify your connection',a)
            self.assertNotIn('Your stated role:',a)
        self.assertIsNone(party.stated_reference('I am not Example Horizon Foods Private Limited'))

if __name__=='__main__':unittest.main()
