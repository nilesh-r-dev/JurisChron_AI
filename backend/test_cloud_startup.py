"""Regression tests for faster startup without skipping security validation."""
import unittest
from unittest.mock import MagicMock, patch
from backend import cloud_check as startup
from backend.cloud_auth_schema import verify_fn, verify_fns


class StartupTests(unittest.TestCase):
    def test_ready_existing_installation_does_not_repeat_migrations(self):
        with patch.object(startup, 'verify_existing_installation', return_value=True), patch.object(startup, 'migrate') as migrate, patch.object(startup, 'ping_database') as ping, patch.object(startup, '_last_ok', False), patch.object(startup, '_last_check', float('-inf')):
            startup.initialize_database()
            migrate.assert_not_called()
            ping.assert_not_called()
            self.assertTrue(startup.ready())
            ping.assert_not_called()

    def test_missing_version_runs_original_migrations_and_verifies(self):
        with patch.object(startup, 'verify_existing_installation', return_value=False), patch.multiple(startup, migrate=MagicMock(), migrate_auth=MagicMock(), migrate_workspace=MagicMock(), migrate_retrieval=MagicMock(), migrate_documents=MagicMock(), ping_database=MagicMock(return_value=True)), patch.object(startup, '_last_ok', False), patch.object(startup, '_last_check', float('-inf')):
            startup.initialize_database()
            for name in ('migrate','migrate_auth','migrate_workspace','migrate_retrieval','migrate_documents','ping_database'):
                getattr(startup, name).assert_called_once()
            self.assertTrue(startup.ready())

    def test_security_failure_stops_startup(self):
        with patch.object(startup, 'verify_existing_installation', side_effect=RuntimeError('unsafe policy')), patch.object(startup, 'migrate') as migrate, patch.object(startup, '_last_ok', False):
            with self.assertRaises(RuntimeError):
                startup.initialize_database()
            migrate.assert_not_called()
            self.assertFalse(startup._last_ok)

    def test_missing_markers_and_failed_verification(self):
        with patch.object(startup, 'connect_database') as connect, patch.object(startup, 'verify_all') as verify:
            cur=connect.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
            cur.fetchone.return_value=(None,)
            self.assertFalse(startup.verify_existing_installation())
            verify.assert_not_called()
            cur.fetchone.return_value=('jc_cloud.schema_migrations',)
            cur.fetchall.return_value=[(1,)]
            self.assertFalse(startup.verify_existing_installation())
            verify.assert_not_called()
            cur.fetchall.return_value=[(i,) for i in range(1,8)]
            verify.return_value=True
            self.assertTrue(startup.verify_existing_installation())
            verify.assert_called_once_with(cur)
            verify.side_effect=RuntimeError('checksum mismatch')
            with self.assertRaises(RuntimeError):
                startup.verify_existing_installation()

    def test_batched_function_checks_keep_all_original_guards(self):
        cur=MagicMock()
        cur.fetchone.return_value=(True,['search_path=""'],False,True,False)
        verify_fn(cur,'jc_auth_internal.example()',True)
        cur.execute.assert_called_once()
        for bad in [(False,['search_path=""'],False,True,False),
                    (True,['search_path=public'],False,True,False),
                    (True,['search_path=""'],True,True,False),
                    (True,['search_path=""'],False,False,False),
                    (True,['search_path=""'],False,True,True),None]:
            cur.fetchone.return_value=bad
            with self.assertRaises(RuntimeError):
                verify_fn(cur,'jc_auth_internal.example()',True)

    def test_grouped_function_checks_reject_every_unsafe_or_missing_function(self):
        expected={'public.a()':False,'jc_auth_internal.a()':True}
        valid=[('public.a()',False,['search_path='],False,True,False),
               ('jc_auth_internal.a()',True,['search_path=""'],False,True,False)]
        cur=MagicMock()
        cur.fetchall.return_value=valid
        verify_fns(cur,expected)
        cur.execute.assert_called_once()
        self.assertEqual(cur.execute.call_args.args[1],(list(expected),))
        for invalid in [
            valid[:1], [valid[0],valid[0]],
            [valid[0],('jc_auth_internal.a()',None,None,None,None,None)],
            [valid[0],('jc_auth_internal.a()',False,['search_path='],False,True,False)],
            [valid[0],('jc_auth_internal.a()',True,['search_path=public'],False,True,False)],
            [valid[0],('jc_auth_internal.a()',True,['search_path='],True,True,False)],
            [valid[0],('jc_auth_internal.a()',True,['search_path='],False,False,False)],
            [valid[0],('jc_auth_internal.a()',True,['search_path='],False,True,True)],
        ]:
            cur.fetchall.return_value=invalid
            with self.assertRaises(RuntimeError):
                verify_fns(cur,expected)


if __name__ == '__main__':
    unittest.main()
