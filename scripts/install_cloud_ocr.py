"""Install verified public Tesseract fast models at build time, not per request."""
import hashlib
import io
import os
from pathlib import Path
import subprocess
import sys
import urllib.request

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/'backend'/'ocr_tessdata'
BASE='https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/'
MODELS={
    'eng':(4113088,'7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2'),
    'hin':(1122751,'4c73ffc59d497c186b19d1e90f5d721d678ea6b2e277b719bee4e2af12271825'),
    'mar':(2118233,'0ba3f2d116972e72fe9e176bc84c38e81dfb6670f4ed1f7f6c8e16a27da7cb61'),
}
def install():
    DATA.mkdir(parents=True,exist_ok=True)
    for lang,(size,digest) in MODELS.items():
        dst=DATA/(lang+'.traineddata')
        existing=dst.read_bytes() if dst.is_file() and dst.stat().st_size==size else b''
        if hashlib.sha256(existing).hexdigest()==digest:
            continue
        with urllib.request.urlopen(BASE+dst.name,timeout=30) as response:
            raw=response.read(size+1)
        if len(raw)!=size or hashlib.sha256(raw).hexdigest()!=digest:
            raise RuntimeError('OCR language data integrity check failed: '+lang)
        temp=dst.with_suffix('.download')
        temp.write_bytes(raw);temp.replace(dst)
    # Fail the build rather than publish an OCR feature without a working
    # model. This is a synthetic image; no private user content is accessed.
    from PIL import Image,ImageDraw,ImageFont
    image=Image.new('L',(1050,330),255)
    ImageDraw.Draw(image).text((45,45),'INVOICE ALPHA 150000\nRepayment due 10 March 2024.',font=ImageFont.load_default(size=42),fill=0,spacing=18)
    payload=io.BytesIO();image.save(payload,'PNG')
    import json
    result=subprocess.run([sys.executable,'-I',str(ROOT/'backend'/'cloud_extract.py'),'image/png'],
       input=payload.getvalue(),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=65,check=True,
       env={'PATH':'/usr/bin:/bin','OMP_THREAD_LIMIT':'1','OMP_NUM_THREADS':'1'})
    extracted=json.loads(result.stdout)
    if extracted['index_status'] not in ('ready','partial') or '150000' not in ' '.join(c['content'] for c in extracted['chunks']):
        raise RuntimeError('OCR synthetic build check failed')
    print('PASS: verified English, Hindi and Marathi OCR models installed; synthetic image text recognized.',flush=True)

if __name__=='__main__':install()
