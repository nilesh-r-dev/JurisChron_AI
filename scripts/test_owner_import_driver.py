"""Driver compatibility tests; no network and no real credentials."""
import ssl
import unittest
from pathlib import Path
from unittest.mock import MagicMock,patch

from import_owner_workspace import connect_pg,HOST,PROJECT,Pg8000Connection

class DriverTests(unittest.TestCase):
    def test_pg8000_uses_verified_tls_and_parameter_binding(self):
        raw=MagicMock()
        cur=raw.cursor.return_value
        cur.description=[('id',),('count',)]
        cur.fetchone.return_value=('fixture',3)
        cur.fetchall.return_value=[('fixture',3),('another',4)]
        with patch('pg8000.dbapi.connect',return_value=raw) as connect:
            with connect_pg('fixture-not-a-secret',str(Path(__file__).with_name('supabase-root-2021.crt'))) as conn:
                opts=connect.call_args.kwargs
                self.assertEqual(opts['host'],HOST)
                self.assertEqual(opts['user'],'postgres.'+PROJECT)
                self.assertTrue(opts['ssl_context'].check_hostname)
                self.assertEqual(opts['ssl_context'].verify_mode,ssl.CERT_REQUIRED)
                self.assertGreaterEqual(opts['ssl_context'].minimum_version,ssl.TLSVersion.TLSv1_2)
                self.assertFalse(raw.autocommit)
                with conn.cursor() as c:
                    c.execute('SELECT %s AS id, %s AS count',('fixture',3))
                    cur.execute.assert_called_once_with('SELECT %s AS id, %s AS count',('fixture',3))
                    self.assertEqual(c.fetchone(),{'id':'fixture','count':3})
                    self.assertEqual(c.fetchall(),[{'id':'fixture','count':3},{'id':'another','count':4}])
                cur.close.assert_called_once()
                conn.commit()
            raw.commit.assert_called_once()
            raw.close.assert_called_once()
            raw.rollback.assert_not_called()

    def test_failure_rolls_back_and_closes_not_commits(self):
        raw=MagicMock()
        with self.assertRaises(ValueError):
            with Pg8000Connection(raw):
                raise ValueError('fixture failure')
        raw.rollback.assert_called_once()
        raw.close.assert_called_once()
        raw.commit.assert_not_called()
