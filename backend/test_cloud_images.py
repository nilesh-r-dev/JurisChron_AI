"""Synthetic, local-only tests for private raster image uploads."""
import io
import unittest
from fastapi import HTTPException
from PIL import Image
from backend.cloud_workspace import file_type
from backend.cloud_extract import extract

class ImageUploadTests(unittest.TestCase):
    def test_images_and_no_claimed_ocr(self):
        for ext,fmt,media in [('jpg','JPEG','image/jpeg'),('jpeg','JPEG','image/jpeg'),('png','PNG','image/png'),('webp','WEBP','image/webp')]:
            with self.subTest(ext=ext):
                buf=io.BytesIO();Image.new('RGB',(8,8),'white').save(buf,fmt)
                self.assertEqual(file_type('fixture.'+ext,buf.getvalue()),media)
                self.assertEqual(extract(buf.getvalue(),media),{'index_status':'no_text','chunks':[]})
    def test_invalid_format(self):
        buf=io.BytesIO();Image.new('RGB',(8,8)).save(buf,'PNG')
        for name,data in [('fake.jpg',buf.getvalue()),('bad.png',b'not a picture'),('x.svg',b'<svg/>')]:
            with self.subTest(name=name),self.assertRaises(HTTPException):file_type(name,data)
    def test_existing_text(self):
        self.assertEqual(file_type('fixture.txt',b'hello'),'text/plain')

if __name__=='__main__':unittest.main()
