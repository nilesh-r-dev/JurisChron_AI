"""Login notifications use only verified identity and original session; no secrets or real email."""
import unittest
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend import cloud_mail as mail
from backend.cloud_auth import verified_identity

class MailTests(unittest.TestCase):
    def setUp(self):
        self.app=FastAPI();self.app.include_router(mail.router);self.client=TestClient(self.app)
    def identity(self):
        self.app.dependency_overrides[verified_identity]=lambda:('fixture','account-id','verified@example.invalid')
    def test_no_anonymous_send(self):
        with patch.object(mail,'send_notice') as send:
            self.assertEqual(self.client.post('/api/auth/login-notice').status_code,401)
            send.assert_not_called()
    def test_unconfigured_never_sends(self):
        self.identity()
        with patch.object(mail,'config',return_value=None),patch.object(mail,'verified_session_id',return_value='session-id'),patch.object(mail,'reserve') as reserve:
            self.assertEqual(self.client.post('/api/auth/login-notice').json()['status'],'not_configured')
            reserve.assert_not_called()
    def test_verified_recipient_only_and_duplicate_block(self):
        self.identity()
        cfg=('fixture','sender@example.invalid')
        with patch.object(mail,'config',return_value=cfg),patch.object(mail,'verified_session_id',return_value='session-id'),patch.object(mail,'reserve',side_effect=[True,False]) as reserve,patch.object(mail,'send_notice',return_value=True) as send,patch.object(mail,'update_result') as result:
            self.assertEqual(self.client.post('/api/auth/login-notice',json={'email':'attacker@example.invalid'}).json()['status'],'accepted')
            self.assertEqual(self.client.post('/api/auth/login-notice').json()['status'],'skipped')
            send.assert_called_once_with('verified@example.invalid',cfg)
            reserve.assert_called_with('account-id','session-id','verified@example.invalid')
            result.assert_called_once_with('account-id','session-id',True)
    def test_mail_failure_does_not_block_login(self):
        self.identity()
        with patch.object(mail,'config',return_value=('fixture','sender@example.invalid')),patch.object(mail,'verified_session_id',return_value='session-id'),patch.object(mail,'reserve',side_effect=RuntimeError('fixture secret')):
            self.assertEqual(self.client.post('/api/auth/login-notice').json(),{'status':'unavailable'})
if __name__=='__main__':unittest.main()
