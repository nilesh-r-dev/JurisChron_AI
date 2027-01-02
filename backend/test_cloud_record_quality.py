"""Synthetic DOCX-style dossier: no owner source content is stored in tests."""
import unittest
from backend import cloud_case_summary as cs, cloud_case_preparation as cp

ROWS=[
 {'document_id':'demo','chunk_no':0,'filename':'demo.docx','content':"""Petitioner: Example Tools Limited
Respondent: Demonstration Works Limited
The central dispute concerns equipment delivery, inspection and payment.
The petitioner denies supplying defective equipment.
The respondent disputes the claimed final payment.
The parties signed a supply agreement on 05 April 2025.
The respondent transferred INR 60,000 to the petitioner on 07 April 2025.
Date
Transaction Description
Amount
05 Apr 2025
Contract signed
100,000
07 Apr 2025
Advance payment
60,000
10 Apr 2025
Invoice issued
100,000
The case file does not provide a fully reconciled statement explaining the later claim.
The independent technical inspection report is not included in the case records."""},
 {'document_id':'demo','chunk_no':1,'filename':'demo.docx','content':"""C. Evidence Identification
Which records demonstrate delivery?
Identify the financial inconsistencies in the case.
13. INSTRUCTIONS FOR AI ANALYSIS
Preserve the direction of payments.
Distinguish a contradiction from a disagreement.
14. FINAL CASE STATUS
Petitioner: Example Tools Limited
Respondent: Demonstration Works Limited
Contract Value: INR 1,00,000
Recorded Payments: INR 60,000
Calculated Original Balance: INR 40,000
Later Principal Amount Claimed: INR 90,000
Additional Damages Claimed: INR 10,000
Total Later Demand: INR 1,00,000
Main Dispute: Equipment quality and unpaid invoices.
Last Recorded Court Proceeding: 12 May 2025
Current Status: Pending.
Final Judgment: Not included in the supplied material."""}
]
class RecordQuality(unittest.TestCase):
    def test_narrative_does_not_repeat_evaluation_questions_or_table(self):
        ans=cs.summarize('Summarize my uploaded case in detail.',ROWS)
        for p in ['Which records demonstrate delivery','Identify the financial inconsistencies','Preserve the direction','Transaction Description Amount']:
            self.assertNotIn(p,ans)
        for p in ['Example Tools Limited','Demonstration Works Limited','INR 40,000','INR 90,000','INR 50,000','Pending']:
            self.assertIn(p,ans)
        self.assertEqual(ans.count('**07 April 2025:**'),1)
    def test_preparation_uses_specific_gap_and_arithmetic(self):
        ans,refs=cp.analyze('Where is my case weak, and which evidence is missing?',ROWS,[])
        self.assertIn('INR 50,000',ans)
        self.assertIn('independent technical inspection report',ans)
        self.assertNotIn('Identify the financial inconsistencies',ans)
        self.assertNotIn('Preserve the direction',ans)
        self.assertTrue(refs)
    def test_no_cross_document_arithmetic_or_conflicting_fields(self):
        conflicting=[*ROWS,{'document_id':'demo','content':'Contract Value: INR 2,00,000'}]
        self.assertEqual(cs.financial_reconciliation(conflicting),[])
        self.assertEqual(cs.financial_reconciliation([{'document_id':'x','content':'Contract Value: INR 1,00,000\nRecorded Payments: INR 60,000'}, {'document_id':'y','content':'Calculated Original Balance: INR 40,000\nLater Principal Amount Claimed: INR 90,000'}]),[])
    def test_retrieval_ignores_evaluation_only_chunk(self):
        from backend.cloud_quality import select_sources
        rows=[{'document_id':'demo','chunk_no':0,'content':'12. QUESTIONS FOR AI\nWhich evidence proves a payment?\nIdentify the payment records.'}, {'document_id':'demo','chunk_no':1,'content':'The respondent made a payment to the petitioner.'}]
        selected=select_sources(rows,'payment')
        self.assertEqual([r['chunk_no'] for r in selected],[1])
    def test_court_preservation_direction_kept(self):
        self.assertIn('Do not dispose of the machine pending inspection.',cs.sentences('Do not dispose of the machine pending inspection.'))
