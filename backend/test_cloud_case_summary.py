import unittest
from backend import cloud_case_summary as case

# Entirely invented examples, not copied from the user's records.
SOURCES=[
    {'document_id':'fixture','chunk_no':1,'content':'Petitioner: Example Company Ltd. Respondent: Sample Company Ltd. This record is a disputed account. 03 June 2025: Inspection. The respondent says that two defects were repaired. 04 June 2025: Invoice. The petitioner disputed the invoice for INR 8000. The buyer reque'},
    {'document_id':'fixture','chunk_no':2,'content':'05 June 2025: Trial. The respondent claims the trial was completed. 06 June 2025: Case position. The case remains pending. No final finding or signed settlement is recorded.'},
    {'document_id':'fixture2','chunk_no':1,'content':'03 June 2025: Inspection. The petitioner alleges two defects were still open.'},
]

class CaseSummaryTest(unittest.TestCase):
    def test_source_only_summary(self):
        ans=case.summarize('Summarize this case in simple language.',SOURCES)
        self.assertIn('### Case summary',ans)
        self.assertIn('Petitioner: Example Company Ltd.',ans)
        self.assertIn('respondent claims',ans)
        self.assertIn('pending',ans)
        self.assertNotIn('buyer reque',ans)
        self.assertIn('[S1]',ans)
        self.assertIn('[S2]',ans)
    def test_specific_date_and_timeline_conflicting_statements(self):
        ans=case.summarize('03 June 2025: what happened and generate timeline',SOURCES)
        self.assertIn('What the records say about 03 June 2025',ans)
        self.assertIn('The respondent says that two defects were repaired.',ans)
        self.assertIn('The petitioner alleges two defects were still open.',ans)
        self.assertIn('Timeline from the retrieved records',ans)
        self.assertLess(ans.index('**03 June 2025'),ans.index('**04 June 2025'))
        self.assertIn('[S3]',ans)
    def test_followup_resolves_original_question(self):
        history=[{'question':'Summarize this case in simple language.'},{'question':'i cant understand explain in simple way'}]
        self.assertEqual(case.focus('explain again',history),history[0]['question'])
        self.assertFalse(case.is_followup('what is traffic rules'))
    def test_detailed_date_followup_preserves_disputed_context(self):
        history=[{'question':'what happened 10 April 2025'}, {'question':'explain in detail what happen exact'}]
        q='explain in detail what happen exact'
        self.assertEqual(case.focus(q,history),history[0]['question'])
        self.assertFalse(case.is_followup('explain Article 191 in detail'))
        records=[{'content':'The claimant alleges that the delivery date was 10 April 2025. The respondent disputes the delivery terms. 10 April 2025: Alleged delivery deadline. 15 April 2025: The claim was filed.'}]
        ans=case.summarize(q,records,case.focus(q,history))
        self.assertIn('10 April 2025',ans)
        self.assertIn('Alleged delivery deadline',ans)
        self.assertIn('claimant alleges',ans)
        self.assertIn('respondent disputes',ans)
        self.assertIn('disputed statements are not court findings',ans)
        self.assertNotIn('The claim was filed',ans)
    def test_unknown_date_is_not_invented(self):
        self.assertIn('No retrieved passage explicitly matches that date.',case.summarize('What happened 09 June 2025?',SOURCES))
    def test_empty_evidence(self):
        self.assertIn('No matching indexed passage',case.summarize('summarize',[]))
    def test_escapes_untrusted_source_markup(self):
        self.assertNotIn('[bad](https://example.invalid)',case.safe_md('[bad](https://example.invalid)'))

if __name__=='__main__':unittest.main()
