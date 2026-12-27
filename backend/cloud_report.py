"""Private source-linked PDF case briefing; no network, no model and no disk output."""
import io
import re
from datetime import datetime, timezone
from xml.sax.saxutils import escape
from pathlib import Path
from fastapi import HTTPException
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from backend import cloud_case_summary as cs
from backend.cloud_quality import select_sources,MAX_ROWS
from backend.cloud_report_analysis import make_brief

NAVY=colors.HexColor('#16324A')
TEAL=colors.HexColor('#157E82')
INK=colors.HexColor('#243649')
MUTED=colors.HexColor('#506477')
PALE=colors.HexColor('#EAF1F5')
BORDER=colors.HexColor('#D9E4EA')

def font_pair():
    # No runtime downloads. System DejaVu gives broader glyph coverage where
    # present. Otherwise use built-in fonts and explicit unsupported-text notes.
    roots=(Path('/usr/share/fonts/truetype/dejavu'),Path('/usr/share/fonts/dejavu'))
    for root in roots:
        if (root/'DejaVuSans.ttf').is_file() and (root/'DejaVuSans-Bold.ttf').is_file():
            for name,file in [('JCReport','DejaVuSans.ttf'),('JCReportBold','DejaVuSans-Bold.ttf')]:
                if name not in pdfmetrics.getRegisteredFontNames():
                    pdfmetrics.registerFont(TTFont(name,str(root/file)))
            return 'JCReport','JCReportBold'
    # ReportLab bundles Bitstream Vera fonts with its package.
    import reportlab
    root=Path(reportlab.__file__).parent/'fonts'
    if (root/'Vera.ttf').is_file() and (root/'VeraBd.ttf').is_file():
        for name,file in [('JCReportVera','Vera.ttf'),('JCReportVeraBold','VeraBd.ttf')]:
            if name not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(name,str(root/file)))
        return 'JCReportVera','JCReportVeraBold'
    return 'Helvetica','Helvetica-Bold'

def build_report(title,rows,inventory=None,mode='brief'):
    if mode not in ('brief','evidence'):
        raise HTTPException(422,'Invalid report type.')
    analysis=make_brief(rows)
    rows=analysis['rows']
    if not rows:raise HTTPException(422,'Index at least one document before creating a report.')
    inventory=inventory if inventory is not None else [
        {'filename':name,'index_status':'indexed','chunks':len({(r.get('document_id'),r.get('chunk_no')) for r in rows if r['filename']==name})}
        for name in dict.fromkeys(r['filename'] for r in rows)]
    refs={}
    def ref(i):
        if i not in refs:refs[i]=len(refs)+1
        return f'[S{refs[i]}]'
    def locator(r):
        return (f"Page {r['page_no']}, " if r.get('page_no') else '')+f"Passage {int(r['chunk_no'])+1}"+(f" · excerpt offset {r['window_start']}" if r.get('window_start',1)>1 else '')
    normal,bold=font_pair()
    omissions=[False]
    def plain(value):
        value=re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]',' ',str(value or ''))
        face=pdfmetrics.getFont(normal).face
        mapping=getattr(face,'charToGlyph',None)
        # Never silently emit missing glyphs or render complex shaping
        # incorrectly. Keep the original evidence available in the workspace.
        def supported(ch):
            if ch in '\n\r\t ':return True
            if '\u0900'<=ch<='\u0dff' or '\u0600'<=ch<='\u08ff' or '\u0590'<=ch<='\u05ff':return False
            if mapping is not None:return bool(mapping.get(ord(ch),0))
            try:ch.encode('cp1252');return True
            except UnicodeEncodeError:return False
        if any(not supported(ch) for ch in value):
            omissions[0]=True
            result=[];missing=False
            for ch in value:
                if supported(ch):
                    result.append(ch);missing=False
                elif not missing:
                    result.append('[text not renderable]');missing=True
            value=''.join(result)
        return escape(value).replace('\n','<br/>')
    styles={
        'title':ParagraphStyle('JC-title',fontName=bold,fontSize=23,leading=29,textColor=NAVY,spaceAfter=12,splitLongWords=True),
        'sub':ParagraphStyle('JC-sub',fontName=normal,fontSize=10,leading=15,textColor=MUTED,spaceAfter=12),
        'h1':ParagraphStyle('JC-h1',fontName=bold,fontSize=15,leading=20,textColor=NAVY,spaceBefore=12,spaceAfter=6,keepWithNext=True),
        'h2':ParagraphStyle('JC-h2',fontName=bold,fontSize=11,leading=15,textColor=TEAL,spaceBefore=9,spaceAfter=4,keepWithNext=True),
        'body':ParagraphStyle('JC-body',fontName=normal,fontSize=10,leading=14,textColor=INK,spaceAfter=5,splitLongWords=True),
        'small':ParagraphStyle('JC-small',fontName=normal,fontSize=8.3,leading=12,textColor=MUTED,spaceAfter=4,splitLongWords=True),
        'cell':ParagraphStyle('JC-cell',fontName=normal,fontSize=9,leading=13,textColor=INK,splitLongWords=True),
        'th':ParagraphStyle('JC-th',fontName=bold,fontSize=9,leading=13,textColor=colors.white),
    }
    def p(value,style='body'):return Paragraph(plain(value),styles[style])
    def table(headers, entries, widths):
        matrix=[[p(x,'th') for x in headers]]+[[p(x,'cell') for x in row] for row in entries]
        obj=Table(matrix,colWidths=widths,repeatRows=1,hAlign='LEFT',splitByRow=1)
        obj.setStyle(TableStyle([
            ('BACKGROUND',(0,0),(-1,0),NAVY),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,PALE]),
            ('VALIGN',(0,0),(-1,-1),'TOP'),('TOPPADDING',(0,0),(-1,-1),5),
            ('BOTTOMPADDING',(0,0),(-1,-1),5),('LEFTPADDING',(0,0),(-1,-1),9),
            ('RIGHTPADDING',(0,0),(-1,-1),9),('LINEBELOW',(0,0),(-1,0),1,TEAL),
            ('LINEBELOW',(0,-1),(-1,-1),.5,BORDER)]))
        return obj
    out=io.BytesIO()
    doc=SimpleDocTemplate(out,pagesize=A4,rightMargin=45,leftMargin=45,topMargin=68,bottomMargin=54,
                          title='JurisChron AI - Case briefing',author='JurisChron AI',pageCompression=1)
    width=A4[0]-90
    total=sum(int(d.get('chunks') or 0) for d in inventory)
    reviewed=len({(r.get('document_id'),r.get('chunk_no')) for r in rows})
    indexed=sum(d.get('index_status') in ('ready','partial','indexed') for d in inventory)
    partial=sum(d.get('index_status')=='partial' for d in inventory)
    now=datetime.now(timezone.utc).strftime('%d %B %Y, %H:%M UTC')
    kind='Professional case brief' if mode=='brief' else 'Case brief with evidence'
    story=[p(kind,'title'),p(title,'h1'),p('Prepared '+now+' | Private case workspace','sub')]
    story.append(table(['Documents','Indexed documents','Passages reviewed'],
        [[str(len(inventory)),str(indexed),str(reviewed)]],[width/3]*3))
    story.append(p(f'Coverage: {indexed} of {len(inventory)} documents indexed ({partial} partial); {reviewed} of {total} saved passages represented in {len(rows)} bounded review excerpts. Only selected findings are reproduced.','small'))
    story.append(p('Executive summary','h1'))
    if analysis['metadata']:
        story.append(table(['Case detail','Recorded information','Source'],
            [[label,statement,ref(i)] for label,statement,i in analysis['metadata']],[width*.31,width*.55,width*.14]))
    def statements(heading,items,empty=None,limit=260):
        if not items and not empty:return
        story.append(p(heading,'h2'))
        if items:
            for f in items:story.append(p(cs.trim(f.text,limit)+' '+ref(f.source)))
        else:story.append(p(empty,'small'))
    statements('Main issue and background',analysis['background'],'No explicit case background was identified.')
    story.append(p('Claims and defenses','h1'))
    statements('Petitioner / plaintiff — stated claims',analysis['claims'],'No clearly attributed plaintiff claims were identified.')
    statements('Respondent / defendant — stated defenses',analysis['defenses'],'No clearly attributed defense statements were identified.')
    story.append(p('Financial analysis','h1'))
    if analysis['financial']:
        story.append(table(['Recorded financial detail','Amount / observation','Source'],
           [[label,value,ref(i)] for label,value,i in analysis['financial']],[width*.51,width*.35,width*.14]))
        for claim,ids in analysis['calculations']:
            story.append(p(claim+' '+' '.join(ref(i) for i in ids)))
        story.append(p('Amounts reflect the source wording. Claimed sums and arithmetic differences are not findings of liability.','small'))
    else:story.append(p('No reliably labeled INR totals were identified. No outstanding amount is inferred.'))
    story.append(p('Chronology of dated records','h1'))
    if analysis['timeline']:
        story.append(table(['Date','Statement in record','Source'],
            [[date.strftime('%d %b %Y'),cs.trim(event,150),ref(i)] for date,event,i in analysis['timeline']],
            [width*.20,width*.65,width*.15]))
        if analysis['timeline_total']>len(analysis['timeline']):
            story.append(p(f"Selected {len(analysis['timeline'])} of {analysis['timeline_total']} distinct dated mentions. Open the original records for the complete chronology.",'small'))
    else:story.append(p('No sufficiently clear dated events were identified.'))
    story.append(p('Issues requiring verification','h1'))
    statements('Disputed or unresolved issues',analysis['issues'],'No specific unresolved issue was identified from the reviewed passages.')
    statements('Missing or incomplete supporting material',analysis['missing'],
               'No explicit missing-document entries were identified; review originals for completeness.',limit=195)
    story.append(p('Missing material means not supplied in the reviewed records; it does not prove that the material does not exist.','small'))
    story.append(p('Document inventory','h1'))
    story.append(table(['Document','Index status','Passages'],
        [[cs.trim(r.get('filename',''),110),r.get('index_status','unknown'),str(r.get('chunks',0))] for r in inventory[:12]],
        [width*.62,width*.23,width*.15]))
    if len(inventory)>12:story.append(p(f'{len(inventory)-12} additional documents are visible in Case Library.','small'))
    story.append(p('Review limitations','h1'))
    story.append(p('This is a source-based case brief, not a judgment or independent legal opinion. Verify original documents, OCR results and the current procedural position. No conclusion on final liability or outcome is inferred.','small'))
    # Source reference table, not repeated document content. All displayed
    # bracketed citations resolve to a concrete document/chunk/window.
    if refs:
        story.append(p('Source references','h1'))
        numbered=sorted(refs,key=lambda i:refs[i])
        story.append(table(['Reference','Document','Locator'],[[f'S{refs[i]}',cs.trim(rows[i]['filename'],100),locator(rows[i])] for i in numbered],
                           [width*.16,width*.56,width*.28]))
    if mode=='evidence':
        # Include all cited sources and up to 24 representative windows;
        # do not claim this is a complete copy of every source document.
        key=lambda r:(str(r.get('document_id')),r.get('chunk_no'),r.get('window_start',1))
        indices={key(row):i for i,row in enumerate(rows)}
        extra=select_sources(rows,'case overview timeline',True,24)
        for row in extra:
            i=indices.get(key(row))
            if i is not None:ref(i)
        story.extend([PageBreak(),p('Evidence appendix','title'),
          p(f'{len(refs)} cited or representative saved excerpts. Read the original documents for complete evidence; excerpts may overlap.','sub')])
        for i in sorted(refs,key=lambda i:refs[i]):
            r=rows[i]
            story.extend([p(f"S{refs[i]} | {r['filename']}",'h2'),p(locator(r),'small'),p(r['content'])])
    if omissions[0]:
        story.append(p('Some characters or scripts cannot be rendered by the available PDF fonts. They are explicitly marked; open the original documents to read the complete text.','small'))
    def frame(canvas,doc):
        w,h=A4
        canvas.setFillColor(NAVY);canvas.rect(0,h-42,w,42,fill=1,stroke=0)
        canvas.setFillColor(colors.white);canvas.setFont(bold,11);canvas.drawString(45,h-26,'JurisChron AI')
        canvas.setFont(normal,8);canvas.drawRightString(w-45,h-26,'PRIVATE CASE BRIEF')
        canvas.setStrokeColor(BORDER);canvas.line(45,40,w-45,40)
        canvas.setFont(normal,8);canvas.setFillColor(MUTED);canvas.drawString(45,25,'Source-linked case analysis')
        canvas.drawRightString(w-45,25,f'Page {doc.page}')
    doc.build(story,onFirstPage=frame,onLaterPages=frame)
    return out.getvalue()
