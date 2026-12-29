"""Keep quota errors useful without exposing arbitrary upstream error content."""
import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from fastapi import HTTPException
from backend import cloud_auth


class QuotaErrors(unittest.TestCase):
    def error(self, rpc, message, code='P0001'):
        path='/rest/v1/rpc/'+rpc
        payload=io.BytesIO(json.dumps({'code':code,'message':message,'details':'private'}).encode())
        err=HTTPError(cloud_auth.PROJECT_URL+path,400,'failure',None,payload)
        with patch.object(cloud_auth,'config',return_value='fixture'), patch.object(cloud_auth,'build_opener') as opener:
            opener.return_value.open.side_effect=err
            with self.assertRaises(HTTPException) as caught:
                cloud_auth.upstream(path,'fixture',{})
        return caught.exception.status_code, caught.exception.detail

    def test_known_quota_signals(self):
        self.assertEqual(self.error('jc_reserve_document','Document quota reached'),(409,'Document quota reached'))
        self.assertEqual(self.error('jc_create_case','Case quota reached'),(409,'Case quota reached'))

    def test_untrusted_details_and_mismatched_rpcs_remain_generic(self):
        self.assertEqual(self.error('jc_reserve_document','private DB details'),(409,'Workspace limit reached'))
        self.assertEqual(self.error('jc_create_case','Document quota reached'),(409,'Workspace limit reached'))
        self.assertEqual(self.error('jc_reserve_document','Document quota reached','42501'),(403,'Requested workspace is unavailable or access is denied'))


if __name__=='__main__':
    unittest.main()
