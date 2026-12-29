"""Synthetic court judgment and citation-scope regression tests."""
import re
import unittest
from backend import cloud_case_summary as cs,cloud_quality as quality

HEADER="""IN THE SUPREME COURT OF INDIA
CIVIL APPELLATE JURISDICTION
CIVIL APPEAL NO. 123 OF 2020
J U D G M E N T
3. The appellant Example Person filed CS No. 11/2010 seeking declaration of ownership of property left by Example Parent and Sample Parent. He named the
Page 1 of 5"""
FACTS="""couple's three daughters as defendants in the Suit and claimed himself to be the son of Example Parent and Sample Parent. In their written statement, the defendants denied that the plaintiff is the son of their parents, and as such he is disentitled from any share in their parental property. The defendants also set up an exclusive claim on the property based on the Will dated 12.5.1985 executed by their late mother.
4. Since the plaintiff had refused to give the DNA sample, the view taken was that the Court cannot force the plaintiff to provide DNA sample and accordingly the defendants’ application came to be dismissed by the order dated 12.11.2016 by the learned Trial Judge.
5. Thus aggrieved, the defendants moved the High Court by filing a Revision Petition. The plea for conducting the DNA test on the plaintiff was accordingly allowed by interfering with the contrary view taken by the trial Court.
Page 2 of 5"""
PRECEDENT="""6. This court in Other Party V. Unrelated Party had declared that DNA tests are exceptional. A petition was filed in that case for grant of succession certificate. The Plaintiff claimed to be the deceased’s daughter and the only Class 1 legal heir. The prior appeal stands dismissed.
Page 3 of 5"""
REASONS="""7. In the present case, the plaintiff has led evidence through sworn affidavits of the defendants and his school certificates. The nature of further evidence need not be ordered by the court.
8. The appellant (plaintiff) as noted earlier, has presented evidence. When the plaintiff is unwilling to subject himself to the DNA test, forcing him to undergo one would impinge on his personal liberty and his right to privacy. Seen from this perspective, the impugned judgment merits interference and is set aside. In consequence thereof, the order passed by the learned Trial
Page 4 of 5"""
FINAL="""Court on 12.11.2016 is restored. The suit is ordered to proceed accordingly.
9. With the above order, the appeal stands allowed leaving the parties to bear their respective cost.
………………J.
NEW DELHI
DECEMBER 5, 2020
Page 5 of 5"""

def row(page,text,doc='synthetic'):
    return {'document_id':doc,'filename':doc+'.pdf','page_no':page,'chunk_no':page-1,'content':text}
def fixture():
    return [row(1,HEADER),row(2,FACTS),row(3,PRECEDENT),row(4,REASONS),row(5,FINAL)]

class JudgmentDigestTest(unittest.TestCase):
    def test_ordered_join_and_scope(self):
        sources=quality.select_sources(fixture(),'Summarize this case in simple language.')
        ans=cs.summarize('Summarize this case in simple language.',sources)
        for fact in ('Example Person','claimed to be the son','defendants denied','trial court dismissed','higher court allowed','right to privacy','was restored','appeal was allowed','lawsuit was left to continue'):
            self.assertIn(fact,ans)
        self.assertNotIn('Class 1 legal heir',ans)
        self.assertNotIn('prior appeal',ans)
        self.assertNotIn('does not establish an operative final order',ans)
        self.assertTrue(all(1<=int(n)<=len(sources) for n in re.findall(r'\[S(\d+)\]',ans)))
        restored=next(line for line in ans.splitlines() if 'was restored' in line)
        self.assertEqual({sources[int(x)-1]['page_no'] for x in re.findall(r'\[S(\d+)\]',restored)},{4,5})

    def test_short_followup_and_direct_verdict(self):
        src=fixture();q='Summarize this case in simple language.'
        full=cs.summarize(q,src)
        short=cs.summarize('what',src,q)
        self.assertIn('### In simple terms',short)
        self.assertIn('was restored',short)
        self.assertLess(len(short),len(full)*0.8)
        outcome=cs.summarize('What was the final decision?',src)
        self.assertIn('### Court decision',outcome)
        self.assertIn('appeal was allowed',outcome)
        self.assertNotIn('claimed to be the son',outcome)

    def test_precedent_alone_is_not_final_order(self):
        ans=cs.summarize('Summarize this case',[row(1,HEADER),row(2,FACTS),row(3,PRECEDENT)])
        self.assertNotIn('Class 1 legal heir',ans)
        self.assertNotIn('prior appeal',ans)
        self.assertIn('do not establish an operative final order',ans)

    def test_missing_page_never_stitches_across_gap(self):
        sources=[row(1,HEADER),row(2,FACTS),row(5,FINAL)]
        ans=cs.summarize('Summarize this case',sources)
        self.assertIn('appeal was allowed',ans)
        self.assertNotIn('trial court’s order of 12.11.2016 was restored',ans)

    def test_mixed_document_references_remapped(self):
        sources=fixture()+[row(1,'The respondent disputes the invoice for INR 5000. The case remains pending.','separate-record')]
        ans=cs.summarize('Summarize this case',sources)
        self.assertIn('Other case records',ans)
        self.assertIn('INR 5000. [S6]',ans)
        self.assertNotIn('Class 1 legal heir',ans)

    def test_keep_opening_and_closing_adjacent_passages(self):
        records=fixture()
        middle=[row(i,'The court considered the application. The parties argued about legal issues.',doc='synthetic') for i in range(6,12)]
        # With a small budget, higher-priority opening and end are kept.
        picked=quality.select_sources(records,'Summarize this case',limit=4)
        self.assertEqual({x['page_no'] for x in picked},{1,2,4,5})
