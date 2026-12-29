import re
import unittest
from backend import cloud_case_narrative as narrative, cloud_case_summary as summary, cloud_quality as quality

def row(n, body):
    return {'document_id':'sample','filename':'synthetic.pdf','chunk_no':n,'page_no':n+1,'content':body,'source_kind':'private_case'}

# Out-of-order pages like a scanned or compiled evidence bundle, deliberately
# not tied to the user's particular filenames, parties, or 2026 dates.
ROWS=[
    row(0,'''CASE-4 | FICTIONAL CASE FILE
ORD-02 / COURT PROCEEDING
10 August 2025
Interim hearing and directions
Court order | Civil case
The dispute concerns the delivery and acceptance of machinery.
Directions recorded
Both parties shall produce the originals of the agreement by 24 August 2025.
The matter is listed for further hearing on 02 September 2025.
This order does not decide final liability.
Page 1 of 5'''),
    row(1,'''16 March 2025
Supplier technician's service ticket
Ticket ST-02 | Machine Q
Observed figures
Average accepted output
32 pouches/minute
Seal quality on sample of 100
7 failed seals
Different remarks on same ticket
The buyer's supervisor stated that the complaint was not closed.
The report does not resolve the cause of the failures.'''),
    row(2,'''24 February 2025
Production trial and quality control
sheet
Trial T-02 | Q machine
Results recorded
Parameter
Contract reference
Observed
Accepted throughput
At least 40/min
28/min
Failed seals
At most 2 per 100
11 per 100
Remarks by participants
The final acceptance box is blank.
The defendant disputes the method of measurement.'''),
    row(3,'''16 January 2025
Purchase order and agreed specifications
Purchase order A | Purchaser and supplier
The parties agree to supply one packaging machine.
The total contract value is INR 12,80,000.
Supplier shall deliver by 10 February 2025.
The machine shall achieve at least 40 accepted pouches per minute.
The parties shall conduct a joint production trial; written acceptance shall be signed after satisfactory results.
Any extension of the delivery date shall be confirmed in writing.'''),
    row(4,'''14 July 2025
Defendant's written statement
Supply agreement A | Civil case
The defendant alleges that on 09 February 2025 the plaintiff orally agreed to a revised schedule.
No written extension is attached to the statement.
The defendant claims the full INR 7,68,000 as outstanding.
The defendant contends that the equipment operated with suitable film.
The defendant acknowledges that the separately signed final acceptance certificate is not enclosed.'''),
    row(5,'''05 June 2025
Plaint and statement of claim
Court | Civil case
Plaintiff: Example Food Ltd.
Defendant: Sample Packaging Ltd.
The plaintiff alleges that delivery occurred eight days late.
The plaintiff paid INR 5,12,000 on 19 January 2025.
Relief claimed
Advance refund
5,12,000
Corrective work
78,500
Substitute equipment rental
40,000
Principal total sought
6,30,500
Evidence cited
The plaintiff requests interest and costs.'''),
]

class NarrativeTests(unittest.TestCase):
    def test_ordered_grouped_timeline(self):
        t=narrative.workspace_timeline(ROWS)
        ds=[x['date'] for x in t]
        self.assertEqual(ds,sorted(set(ds)))
        self.assertEqual(ds[0],'2025-01-16')
        self.assertEqual(ds[-1],'2025-09-02')
        self.assertTrue(all(x['description'] and x['sources'] for x in t))
        self.assertNotIn('Directions recorded Both',str(t[0]['description']))
        dates={x['date']:x for x in t}
        self.assertIn('28 per minute',dates['2025-02-24']['description'])
        self.assertIn('11 failed seals',dates['2025-02-24']['description'])
        self.assertIn('not confirmation',dates['2025-09-02']['description'])
        self.assertIn('alleges',dates['2025-02-09']['description'])
        self.assertIn('No written extension',dates['2025-02-09']['description'])
    def test_overview_and_followup(self):
        q='Summarize this case in simple language.'
        sources=quality.select_sources(ROWS,q)
        first=summary.summarize(q,sources)
        later=summary.summarize('what',sources,q)
        for answer in (first,later):
            for expected in ('12,80,000','6,30,500','7,68,000','28 per minute','02 September 2025','does not decide final liability','Why these facts matter'):
                self.assertIn(expected,answer)
            self.assertTrue(all(1<=int(n)<=len(sources) for n in re.findall(r'\[S(\d+)\]',answer)))
            self.assertNotIn('Results recorded Parameter Contract reference',answer)
        self.assertNotEqual(first,later)
        self.assertIn('Why the dispute remains unresolved',later)
    def test_plain_document_and_invalid_date(self):
        r=row(0,'10 March 2024: Payment was due.\n10 March 2024: The defendant disputed the payment.\n31/02/2024 invalid')
        t=narrative.workspace_timeline([r])
        self.assertEqual(len(t),1)
        self.assertIn('payment',t[0]['description'].lower())
        self.assertNotIn('invalid',t[0]['description'])
    def test_isolated_date_not_fabricated(self):
        self.assertEqual(narrative.workspace_timeline([row(0,'10 March 2024')]),[])

if __name__=='__main__':unittest.main()
