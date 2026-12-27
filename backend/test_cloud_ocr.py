"""Tests use only generated images and never send private files to a provider."""
import io
import unittest
from unittest.mock import patch
from PIL import Image,ImageDraw,ImageFont
from backend.cloud_retrieval import extract_bounded
from backend.cloud_extract import OCR_DATA

def fixture(fmt,blank=False):
    image=Image.new('L',(1050,350),255)
    if not blank:
        ImageDraw.Draw(image).text((30,30),'INVOICE ALPHA 150000\nRepayment due 10 March 2024.',fill=0,font=ImageFont.load_default(size=42),spacing=18)
    buffer=io.BytesIO();image.save(buffer,fmt);return buffer.getvalue()

@unittest.skipUnless((OCR_DATA/'eng.traineddata').is_file(),'Install OCR resources first')
class OCRTest(unittest.TestCase):
    def test_real_ocr_in_bounded_worker(self):
        for fmt,media in [('PNG','image/png'),('JPEG','image/jpeg'),('WEBP','image/webp')]:
            with self.subTest(media=media):
                result=extract_bounded(fixture(fmt),media)
                self.assertIn(result['index_status'],('ready','partial'))
                text=' '.join(c['content'] for c in result['chunks'])
                self.assertIn('150000',text)
                self.assertIn('10 March 2024',text)
    def test_blank_image_has_no_invented_text(self):
        self.assertEqual(extract_bounded(fixture('PNG',True),'image/png'),{'index_status':'no_text','chunks':[]})
    def test_corrupt_image_fails(self):
        self.assertEqual(extract_bounded(b'not a png','image/png'),{'index_status':'failed','chunks':[]})

if __name__=='__main__':unittest.main()
