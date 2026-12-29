"""Synthetic regression coverage for private line-wrapped judgments."""
import re
import unittest
from backend import cloud_case_summary as cs,cloud_quality as quality,cloud_chat as chat

BODY="""Heard Ms. Example Counsel, the learned counsel for the
appellant (plaintiff). Also heard Mr. Other Counsel,
the learned Senior Counsel appearing for the respondents
(defendants).
3. The appellant Example Person filed CS No. 99/2014 seeking
declaration of ownership of property, left behind by late
Example Parent and late Sample Parent. He arrayed the
Page 1 of 15
couple's daughters as defendants in the Suit and
claimed himself to be the son of Example Parent and
Sample Parent. In their written statement, the defendants denied
that the plaintiff is the son of their parents (Example Parent
and Sample Parent), and as such he is disentitled from any
share in their parental property. The defendants also set
up an exclusive claim on the property based on the Will
dated 16.4.1982 (registered on 25.4.1982) executed by their
late mother Sample Parent."""
def row(n,text,doc='example',page=1):
    return {'document_id':doc,'filename':doc+'.pdf','chunk_no':n,'page_no':page,'content':text,'source_kind':'private_case'}

class ReadableCaseTest(unittest.TestCase):
    def test_wrapped_summary_contains_claim_and_denial_not_fragments(self):
        sources=[row(0,BODY),row(1,'litigation where the interest will have to be balanced and\nwhere the plaintiff is unwilling to submit to testing.\nThe court considered the request for a DNA test.')]
        answer=cs.summarize('Summarize this case in simple language.',sources)
        for fact in ('Example Person filed CS No. 99/2014','asking the court to declare ownership','claimed to be the son','defendants denied','alone were entitled','Will dated 16.4.1982','DNA test'):
            self.assertIn(fact,answer)
        self.assertNotIn('Amounts and financial records',answer)
        self.assertNotIn('Page 1 of 15',answer)
        self.assertNotIn('litigation where the interest',answer)
        self.assertNotIn('where the plaintiff is unwilling',answer)
        self.assertTrue(all(1<=int(n)<=len(sources) for n in re.findall(r'\[S(\d+)\]',answer)))

    def test_person_role_uses_exact_name_and_complete_sentence(self):
        a=cs.summarize('who is Ms. Example Counsel',[row(0,BODY)])
        self.assertIn('lawyer representing the appellant (plaintiff)',a)
        self.assertIn('[S1]',a)
        self.assertNotIn('Other Counsel',a)

    def test_pasted_explanation_not_date_search_and_last_sentence_preserved(self):
        q=BODY+' explain what in this section'
        self.assertTrue(cs.excerpt_question(q))
        self.assertEqual(cs.question_dates(q),())
        self.assertTrue(chat.use_case_context(q,'case'))
        good=row(0,BODY)
        unrelated=row(1,'On 16.4.1982 a different unrelated record was filed.')
        results=quality.select_sources([unrelated,good],q)
        self.assertEqual(results[0],good)
        a=cs.summarize(q,results)
        self.assertIn('Explanation in simple language',a)
        self.assertIn('Will dated 16.4.1982',a)
        self.assertIn('made by their late mother',a)
        self.assertNotIn('unrelated record',a)
        self.assertNotIn('What the records say about',a)

    def test_pasted_unindexed_sentence_does_not_get_fabricated_reference(self):
        q=BODY+' explain this section'
        a=cs.summarize(q,[])
        self.assertIn('Points without a source reference',a)
        self.assertNotIn('[S1]',a)
        self.assertIn('Will dated',a)

    def test_bare_what_keeps_previous_case_topic(self):
        prev='Summarize this case in simple language.'
        self.assertTrue(cs.is_followup('what'))
        self.assertEqual(cs.focus('what',[{'question':prev}]),prev)
        a=cs.summarize('what',[row(0,BODY)],cs.focus('what',[{'question':prev}]))
        self.assertIn('Example Person',a)
        self.assertNotIn('No matching indexed passage',a)

    def test_exact_overlap_reassembles_sentence_and_tracks_passages(self):
        full='The plaintiff filed a civil suit requesting ownership of the disputed property. The defendants disputed the claim and relied on the written will made by their late mother. The court scheduled the hearing.'
        # Each original passage truncates a sentence. Exact overlap makes the
        # complete wording available with an accurate combined citation.
        a=row(0,full[:122]);b=row(1,full[60:])
        joined=quality.stitch_overlapping_rows([a,b])
        self.assertEqual(len(joined),1)
        self.assertEqual(joined[0]['content'],full)
        self.assertIn('Passages 1–2',joined[0]['source_reference'])
        self.assertEqual(len(quality.stitch_overlapping_rows([a,{**b,'document_id':'other'}])),2)
        self.assertEqual(len(quality.stitch_overlapping_rows([a,{**b,'page_no':2}])),2)

    def test_no_paraphrased_false_outcome_or_money(self):
        a=cs.summarize('Summarize this case in simple language.',[row(0,'The defendants denied the claim. The court noted that conflicting interests must be balanced. The case remains pending.')])
        self.assertIn('denied the claim',a)
        self.assertIn('pending',a)
        self.assertNotIn('Amounts and financial records',a)

if __name__=='__main__':unittest.main()
