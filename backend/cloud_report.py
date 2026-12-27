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
from reportlab.lib.enums import TA_LEFT
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from backend import cloud_case_summary as cs
from backend.cloud_quality import select_sources,MAX_ROWS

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

def build_report(title,rows,inventory=None):
    rows=list(rows)[:MAX_ROWS]
    sources=select_sources(rows,'case overview timeline',True,24)
    if not sources:raise HTTPException(422,'Index at least one document before creating a report.')
    inventory=inventory if inventory is not None else [
        {'filename':name,'index_status':'indexed','chunks':sum(r['filename']==name for r in rows)}
        for name in dict.fromkeys(r['filename'] for r in rows)]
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
        'h1':ParagraphStyle('JC-h1',fontName=bold,fontSize=15,leading=20,textColor=NAVY,spaceBefore=16,spaceAfter=8,keepWithNext=True),
        'h2':ParagraphStyle('JC-h2',fontName=bold,fontSize=11,leading=15,textColor=TEAL,spaceBefore=9,spaceAfter=4,keepWithNext=True),
        'body':ParagraphStyle('JC-body',fontName=normal,fontSize=10.2,leading=15.5,textColor=INK,spaceAfter=7,splitLongWords=True),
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
            ('VALIGN',(0,0),(-1,-1),'TOP'),('TOPPADDING',(0,0),(-1,-1),8),
            ('BOTTOMPADDING',(0,0),(-1,-1),8),('LEFTPADDING',(0,0),(-1,-1),9),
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
    story=[p('Case briefing','title'),p(title,'h1'),p('Prepared '+now+' | Private case workspace','sub')]
    story.append(table(['Documents','Indexed documents','Passages reviewed','Cited excerpts'],
        [[str(len(inventory)),str(indexed),str(reviewed),str(len(sources))]],[width*.24,width*.26,width*.26,width*.24]))
    story.extend([p('Executive summary','h1'),
        p('This briefing organizes statements in the retrieved case records. Source labels identify exact excerpts; allegations and disputed accounts are not court findings.'),
        p(f'Index coverage: {indexed} of {len(inventory)} documents indexed; {partial} partial; {reviewed} of {total} saved passages represented in {len(rows)} bounded review excerpts. Up to {len(sources)} representative excerpts are cited. Documents not indexed or outside the review limit may contain additional evidence.','small')])
    sections=cs.evidence_sections(sources,3)
    if not sections:
        story.append(p('The retrieved material does not support a categorized case summary. Review the evidence excerpts below.'))
    for label,items in sections:
        story.append(p(label,'h2'))
        for i,statement in items:story.append(p(cs.trim(statement,690)+f' [S{i}]'))
    if not any(cs.STATUS.search(x['content']) for x in sources):
        story.append(p('Final outcome or next hearing not established by the selected excerpts.','small'))
    story.append(p('Chronology of dated records','h1'))
    events=cs.extract_events(sources)
    if events:
        # Limit table to bounded, genuinely dated material; repeat header over pages.
        story.append(table(['Date','Statement in record','Source'],
            [[d.strftime('%d %b %Y'),cs.trim(short,320),f'S{i}'] for d,i,short,_ in events[:50]],
            [width*.20,width*.67,width*.13]))
        if len(events)>50:story.append(p('Additional dated mentions exist in the selected excerpts.','small'))
    else:story.append(p('No explicit dated event was identified in the selected excerpts.'))
    story.append(p('Document inventory','h1'))
    story.append(table(['Document','Index status','Passages'],
        [[cs.trim(r.get('filename',''),220),r.get('index_status','unknown'),str(r.get('chunks',0))] for r in inventory],
        [width*.62,width*.23,width*.15]))
    story.extend([PageBreak(),p('Evidence appendix','title'),
       p('Source references below correspond to the bracketed labels used throughout the briefing. Excerpts are copied from the saved case passages; compare with the original document.','sub')])
    for i,r in enumerate(sources,1):
        locator=(f"Page {r['page_no']}, " if r.get('page_no') else '')+f"Passage {int(r['chunk_no'])+1}"+(f" · excerpt offset {r['window_start']}" if r.get('window_start',1)>1 else '')
        story.extend([p(f"S{i}  |  {r['filename']}",'h2'),p(locator,'small'),p(r['content'])])
    story.append(p('Review limitations','h1'))
    story.append(p('This report is a source-based case brief, not a judgment or an independent legal opinion. Verify the original documents, OCR accuracy, applicable law and the current procedural position before relying on the report.'))
    if omissions[0]:
        story.append(p('Some characters or scripts cannot be rendered by the available PDF fonts. They are explicitly marked; open the original documents to read the complete text.'))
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
