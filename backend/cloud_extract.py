"""Bounded document extraction worker. Never uses network or external AI."""
import io
import json
import re
import sys
import time
import zipfile
from xml.etree import ElementTree as ET
from pathlib import Path

IMAGE_MEDIA={'image/jpeg':'JPEG','image/png':'PNG','image/webp':'WEBP'}
OCR_DATA=Path(__file__).resolve().with_name('ocr_tessdata')

MAX_FILE=10*1024*1024
MAX_TEXT=160000
MAX_CHUNKS=160
MAX_PAGES=120
MAX_PDF_OCR_PAGES=3
MAX_XML=8*1024*1024
SIZE=1500
OVERLAP=120
W='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'

def clean(text):
    text=re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\x7f]',' ',text)
    return re.sub(r'[ \t]+',' ',text).strip()

def chunks_of(text):
    start=0
    while start<len(text):
        end=min(len(text),start+SIZE)
        if end<len(text):
            split=max(text.rfind(' ',start+SIZE//2,end),text.rfind('\n',start+SIZE//2,end))
            if split>start:end=split
        part=text[start:end].strip()
        if part:yield part
        if end>=len(text):break
        start=max(start+1,end-OVERLAP)

def parse_docx(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        entries=z.infolist()
        if len(entries)>1000 or sum(x.file_size for x in entries)>40*1024*1024:
            raise ValueError()
        xml=z.getinfo('word/document.xml')
        if xml.file_size>MAX_XML:raise ValueError()
        raw=z.read(xml).decode('utf-8-sig')
        if re.search(r'<!\s*(DOCTYPE|ENTITY)',raw,re.I):raise ValueError()
        root=ET.fromstring(raw)
        # Preserve hard line breaks and tabs inside a Word paragraph, not
        # just text runs. Existing document/table order is unchanged.
        def paragraph(p):
            pieces=[]
            for e in p.iter():
                if e.tag==W+'t':pieces.append(e.text or '')
                elif e.tag in (W+'br',W+'cr'):pieces.append('\n')
                elif e.tag==W+'tab':pieces.append('\t')
            return ''.join(pieces)
        return '\n'.join(paragraph(p) for p in root.iter(W+'p'))

def image_text(data,media):
    # Run only inside the bounded extraction process. Models are installed at
    # build time; neither Tesseract nor this worker sends data over the network.
    from PIL import Image,ImageOps
    from tesserocr import PyTessBaseAPI,OEM,PSM
    with Image.open(io.BytesIO(data),formats=[IMAGE_MEDIA[media]]) as original:
        if original.width*original.height>24000000 or getattr(original,'n_frames',1)!=1:
            raise ValueError('Invalid image dimensions')
        # JPEG draft reduces memory for large scans before decoding. Other
        # formats are converted to grayscale before EXIF rotation/resizing.
        original.draft('L',(1800,2200))
        image=original.convert('L')
    image=ImageOps.exif_transpose(image)
    reduced=image.width>1800 or image.height>2200
    image.thumbnail((1800,2200),Image.Resampling.LANCZOS)
    image=ImageOps.autocontrast(image)
    with PyTessBaseAPI(path=str(OCR_DATA),lang='eng+hin+mar',oem=OEM.LSTM_ONLY,psm=PSM.AUTO) as api:
        api.SetImage(image)
        text=api.GetUTF8Text() or ''
        confidence=api.MeanTextConf()
    if not any(c.isalnum() for c in text):
        return '',False
    # Label uncertain or reduced-resolution recognition as partial. Do not
    # invent missing characters; leave the original file available for review.
    return text,confidence<65 or reduced

def pdf_pages(data,pdf):
    """OCR blank-text PDF pages only, with bounded pixel/page budgets.

    PDFium is local. Render one raster at a time and close native handles.
    Unprocessed, failed, or low-confidence pages are explicitly partial.
    """
    raster=None;attempts=0
    try:
        for i in range(min(len(pdf.pages),MAX_PAGES)):
            text=pdf.pages[i].extract_text() or ''
            if any(ch.isalnum() for ch in text):
                yield i+1,text,False
                continue
            recognized='';uncertain=True
            if attempts<MAX_PDF_OCR_PAGES and time.process_time()<7:
                attempts+=1
                try:
                    import pypdfium2 as pdfium
                    if raster is None:raster=pdfium.PdfDocument(data)
                    page=raster[i]
                    try:
                        width,height=page.get_size()
                        if width<=0 or height<=0:raise ValueError()
                        scale=min(2.5,1800/width,2200/height)
                        bitmap=page.render(scale=scale)
                        try:
                            image=bitmap.to_pil().convert('L')
                            buffer=io.BytesIO();image.save(buffer,'PNG')
                        finally:bitmap.close()
                    finally:page.close()
                    recognized,uncertain=image_text(buffer.getvalue(),'image/png')
                    uncertain=uncertain or not bool(recognized.strip())
                except Exception:
                    # No partially invented text on unsupported/corrupt pages.
                    recognized='';uncertain=True
            yield i+1,recognized,uncertain
    finally:
        if raster is not None:raster.close()

def extract(data,media):
    if not data or len(data)>MAX_FILE:raise ValueError()
    partial=False
    if media in IMAGE_MEDIA:
        text,partial=image_text(data,media)
        pages=((None,text,False),)
    elif media=='application/pdf':
        import logging
        logging.disable(logging.CRITICAL)
        from pypdf import PdfReader
        pdf=PdfReader(io.BytesIO(data),strict=False)
        if pdf.is_encrypted:raise ValueError()
        n=len(pdf.pages)
        partial=n>MAX_PAGES
        pages=pdf_pages(data,pdf)
    elif media=='application/vnd.openxmlformats-officedocument.wordprocessingml.document':
        pages=((None,parse_docx(data),False),)
    elif media=='text/plain':
        pages=((None,data.decode('utf-8-sig'),False),)
    else:raise ValueError()
    result=[]
    remaining=MAX_TEXT
    has_blank_page=False
    for page,text,uncertain in pages:
        partial=partial or uncertain
        text=clean(text)
        if not text:
            if page is not None:has_blank_page=True
            continue
        if len(text)>remaining:partial=True
        useful=text[:remaining];remaining-=len(useful)
        for content in chunks_of(useful):
            if len(result)>=MAX_CHUNKS:
                return {'index_status':'partial','chunks':result}
            result.append({'page_no':page,'content':content})
        if remaining<=0:
            partial=True;break
    return {'index_status':('partial' if partial or has_blank_page else 'ready') if result else 'no_text','chunks':result}

def main():
    # Render Linux worker: limits apply before decoding/unpacking the untrusted file.
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS,(250*1024*1024,250*1024*1024))
        # OCR is serialized by the backend and constrained even on a free
        # instance. Document parsers retain their existing limits.
        resource.setrlimit(resource.RLIMIT_CPU,(12,13))
        resource.setrlimit(resource.RLIMIT_FSIZE,(1024*1024,1024*1024))
        result=extract(sys.stdin.buffer.read(MAX_FILE+1),sys.argv[1])
    except Exception:
        result={'index_status':'failed','chunks':[]}
    sys.stdout.write(json.dumps(result,ensure_ascii=True,separators=(',',':')))

if __name__=='__main__': main()
