import json
import unittest
from contextlib import contextmanager
from unittest.mock import MagicMock,patch
from uuid import UUID
from fastapi import FastAPI,HTTPException
from fastapi.testclient import TestClient
from backend import cloud_document_actions as actions
from backend import cloud_retrieval as retrieval
from backend import cloud_workspace as workspace

UID='00000000-0000-4000-8000-000000000001'
DOC=UUID('00000000-0000-4000-8000-000000000002')
IDENTITY=('test-token',UID,'fixture@example.invalid')
PATH=UID+'/'+str(DOC)
ROW={'id':DOC,'filename':'Example.pdf','media_type':'application/pdf','storage_path':PATH,'deletion_pending':False}
PENDING={'storage_path':PATH,'deletion_pending':True}

def database(*cursors):
    calls=iter(cursors)
    @contextmanager
    def connection(identity):
        assert identity==IDENTITY
        yield next(calls)
    return connection

def cursor(*rows):
    cur=MagicMock()
    cur.fetchone.side_effect=rows
    return cur

def statements(cur):
    return [str(call.args[0]) for call in cur.execute.call_args_list]

class DocumentTests(unittest.TestCase):
    def test_valid_name_only_preserves_extension(self):
        self.assertEqual(actions.checked_filename('Revised name.pdf','Example.pdf','application/pdf'),'Revised name.pdf')
        for invalid in ('../other.pdf','folder\\other.pdf','Example.exe','.pdf','Name\n.pdf','  .pdf','Name.docx'):
            with self.assertRaises(HTTPException):
                actions.checked_filename(invalid,'Example.pdf','application/pdf')
    def test_rename_is_owner_scoped_and_only_changes_name(self):
        c=cursor(ROW)
        with patch.object(actions,'db',database(c)):
            response=actions.rename_document(DOC,actions.RenameDocument(filename='Renamed.pdf'),IDENTITY)
        self.assertEqual(json.loads(response.body)['filename'],'Renamed.pdf')
        self.assertEqual(c.execute.call_args_list[0].args[1],(UID,DOC))
        self.assertEqual(c.execute.call_args_list[1].args[1],('Renamed.pdf',UID,DOC))
        self.assertNotIn('storage_path=',statements(c)[1])
    def test_invalid_owner_has_no_write_or_storage_call(self):
        for fn in (lambda:actions.rename_document(DOC,actions.RenameDocument(filename='Renamed.pdf'),IDENTITY),lambda:actions.delete_document(DOC,IDENTITY)):
            c=cursor(None)
            with patch.object(actions,'db',database(c)),patch.object(actions,'remove_object') as remove:
                with self.assertRaises(HTTPException) as exc:fn()
                self.assertEqual(exc.exception.status_code,404)
                remove.assert_not_called()
            self.assertEqual(len(statements(c)),1)
    def test_pending_document_cannot_be_renamed_downloaded_or_indexed(self):
        c=cursor({**ROW,'deletion_pending':True})
        with patch.object(actions,'db',database(c)):
            with self.assertRaises(HTTPException):
                actions.rename_document(DOC,actions.RenameDocument(filename='Renamed.pdf'),IDENTITY)
        with patch.object(workspace,'rpc',return_value={**ROW,'deletion_pending':True,'uploaded':True}),patch.object(workspace,'storage_request') as storage:
            with self.assertRaises(HTTPException):workspace.download(DOC,IDENTITY)
            storage.assert_not_called()
        with patch.object(retrieval,'rpc',return_value={**ROW,'deletion_pending':True,'uploaded':True}),patch.object(retrieval,'verified_session_id',return_value='fixture'),patch.object(retrieval,'storage_request') as storage:
            with self.assertRaises(HTTPException):retrieval.index_document(DOC,IDENTITY)
            storage.assert_not_called()
    def test_delete_commits_pending_then_removes_storage_then_one_document(self):
        first=cursor(ROW,{'present':True});second=cursor(PENDING,{'present':False})
        with patch.object(actions,'db',database(first,second)),patch.object(actions,'remove_object') as remove:
            response=actions.delete_document(DOC,IDENTITY)
        remove.assert_called_once_with('test-token',PATH)
        self.assertEqual(json.loads(response.body),{'id':str(DOC),'deleted':True})
        self.assertIn('deletion_pending=true',statements(first)[1])
        self.assertIn('DELETE FROM jc_cloud.documents WHERE owner_id=%s AND id=%s',statements(second)[2])
        self.assertEqual(second.execute.call_args.args[1],(UID,DOC))
        self.assertNotIn('DELETE FROM storage.objects',' '.join(statements(first)+statements(second)))
    def test_storage_error_leaves_pending_for_retry(self):
        first=cursor(ROW,{'present':True})
        with patch.object(actions,'db',database(first)),patch.object(actions,'remove_object',side_effect=HTTPException(503,'Retry')):
            with self.assertRaises(HTTPException):actions.delete_document(DOC,IDENTITY)
        self.assertFalse(any('DELETE FROM' in s for s in statements(first)))
    def test_unconfirmed_storage_delete_never_removes_metadata(self):
        first=cursor(ROW,{'present':True});second=cursor(PENDING,{'present':True})
        with patch.object(actions,'db',database(first,second)),patch.object(actions,'remove_object'):
            with self.assertRaises(HTTPException):actions.delete_document(DOC,IDENTITY)
        self.assertFalse(any('DELETE FROM' in s for s in statements(second)))
    def test_retry_after_object_already_deleted(self):
        first=cursor({**ROW,'deletion_pending':True},{'present':False});second=cursor(PENDING,{'present':False})
        with patch.object(actions,'db',database(first,second)),patch.object(actions,'remove_object') as remove:
            response=actions.delete_document(DOC,IDENTITY)
        remove.assert_not_called()
        self.assertTrue(json.loads(response.body)['deleted'])
    def test_mismatched_storage_path_aborts_before_mutation(self):
        first=cursor({**ROW,'storage_path':UID+'/wrong'})
        with patch.object(actions,'db',database(first)),patch.object(actions,'remove_object') as remove:
            with self.assertRaises(HTTPException):actions.delete_document(DOC,IDENTITY)
        remove.assert_not_called()
        self.assertEqual(len(statements(first)),1)
    def test_storage_request_is_single_path_and_user_token(self):
        with patch.object(actions,'config',return_value='sb_publishable_fixture'),patch.object(actions,'build_opener') as opener:
            opener.return_value.open.return_value.__enter__.return_value.read.return_value=b'[]'
            actions.remove_object('fixture-token',PATH)
        req=opener.return_value.open.call_args.args[0]
        self.assertEqual(req.method,'DELETE')
        self.assertEqual(req.get_header('Authorization'),'Bearer fixture-token')
        self.assertEqual(json.loads(req.data),{'prefixes':[PATH]})
    def test_routes_reject_unauthenticated_requests(self):
        app=FastAPI();app.include_router(actions.router)
        client=TestClient(app)
        url='/api/member/documents/'+str(DOC)
        with patch.object(actions,'db') as conn:
            self.assertEqual(client.patch(url,json={'filename':'New.pdf'}).status_code,401)
            self.assertEqual(client.delete(url).status_code,401)
        conn.assert_not_called()

if __name__=='__main__':unittest.main()
