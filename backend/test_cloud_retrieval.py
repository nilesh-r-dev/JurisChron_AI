"""Synthetic fixture tests, never access actual user files or production credentials."""
import hashlib
import io
import unittest
import zipfile
from unittest.mock import patch
from uuid import UUID
from fastapi import HTTPException
from backend.cloud_extract import extract
from backend.cloud_retrieval import extract_bounded,index_document,verified_session_id

DOCX='application/vnd.openxmlformats-officedocument.wordprocessingml.document'
UID='a1000000-0000-4000-8000-000000000001'
ID='a1000000-0000-4000-8000-000000000002'
def make_docx(xml):
    b=io.BytesIO()
    with zipfile.ZipFile(b,'w') as z:z.writestr('word/document.xml',xml)
    return b.getvalue()
def sample_pdf():
    from pypdf import PdfWriter
    from pypdf.generic import DictionaryObject,NameObject,DecodedStreamObject
    w=PdfWriter();page=w.add_blank_page(width=595,height=842)
    stream=DecodedStreamObject();stream.set_data(b'BT /F1 12 Tf 50 700 Td (Invoice Alpha 150000) Tj ET')
    page[NameObject('/Contents')]=w._add_object(stream)
    page[NameObject('/Resources')]=DictionaryObject({NameObject('/Font'):DictionaryObject({NameObject('/F1'):DictionaryObject({NameObject('/Type'):NameObject('/Font'),NameObject('/Subtype'):NameObject('/Type1'),NameObject('/BaseFont'):NameObject('/Helvetica')})})})
    b=io.BytesIO();w.write(b);return b.getvalue()
class RetrievalTest(unittest.TestCase):
    def test_txt_bounds(self):
        r=extract(b'Invoice Alpha 150000','text/plain')
        self.assertEqual(r['index_status'],'ready')
        self.assertIn('150000',r['chunks'][0]['content'])
        r=extract(b'a '*100000,'text/plain')
        self.assertEqual(r['index_status'],'partial')
        self.assertLessEqual(len(r['chunks']),160)
    def test_pdf_page_citation(self):
        r=extract_bounded(sample_pdf(),'application/pdf')
        self.assertEqual(r['index_status'],'ready')
        self.assertEqual(r['chunks'][0]['page_no'],1)
        self.assertIn('Invoice Alpha 150000',r['chunks'][0]['content'])
    def test_docx_and_attack(self):
        xml='<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Fixture loan</w:t></w:r></w:p></w:body></w:document>'
        self.assertIn('Fixture loan',extract_bounded(make_docx(xml),DOCX)['chunks'][0]['content'])
        self.assertEqual(extract_bounded(make_docx('<!DOCTYPE x [<!ENTITY x "expansion">]>'+xml),DOCX)['index_status'],'failed')
        self.assertEqual(extract_bounded(b'%PDF-broken','application/pdf')['index_status'],'failed')
    def test_cross_account_rejected_before_read(self):
        with patch('backend.cloud_retrieval.verified_session_id',return_value=UID),patch('backend.cloud_retrieval.rpc',side_effect=HTTPException(403,'denied')),patch('backend.cloud_retrieval.storage_request') as read:
            with self.assertRaises(HTTPException) as cm:index_document(UUID(ID),('fixture',UID,'a@example.invalid'))
            self.assertEqual(cm.exception.status_code,403);read.assert_not_called()
    def test_integrity_failure_never_indexes(self):
        meta={'id':ID,'case_id':ID,'storage_path':UID+'/'+ID,'uploaded':True,'size_bytes':1,'sha256':hashlib.sha256(b'a').hexdigest(),'media_type':'text/plain'}
        with patch('backend.cloud_retrieval.verified_session_id',return_value=UID),patch('backend.cloud_retrieval.rpc',side_effect=[meta,[{'id':ID,'index_status':'pending'}]]),patch('backend.cloud_retrieval.storage_request',return_value=b'b'),patch('backend.cloud_retrieval.save_index') as save:
            with self.assertRaises(HTTPException) as cm:index_document(UUID(ID),('fixture',UID,'a@example.invalid'))
            self.assertEqual(cm.exception.status_code,409);save.assert_not_called()
if __name__=='__main__':unittest.main()
