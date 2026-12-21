"""Cloud authentication migration, separate from immutable v1."""
import hashlib
from pathlib import Path
from backend.cloud_schema import connect_database, migration_data, verify_schema

VERSION = 2
PATH = Path(__file__).with_name('cloud_auth_v2.sql')
FUNCTIONS = ('public.jc_get_profile()', 'public.jc_save_profile(text,integer,text)')


def verify_auth_schema(cur, checksum):
    cur.execute('SELECT checksum FROM jc_cloud.schema_migrations WHERE version=%s', (VERSION,))
    if cur.fetchone() != (checksum,):
        raise RuntimeError('Auth migration checksum mismatch')
    for signature in FUNCTIONS:
        cur.execute('''SELECT p.prosecdef, p.proconfig FROM pg_catalog.pg_proc p
            WHERE p.oid=pg_catalog.to_regprocedure(%s)''', (signature,))
        row = cur.fetchone()
        if not row or not row[0] or not row[1] or not any(x in ('search_path=""', 'search_path=') for x in row[1]):
            raise RuntimeError('Unsafe auth function configuration')
        for role, allowed in [('anon',False),('authenticated',True),('service_role',False)]:
            cur.execute('SELECT has_function_privilege(%s,%s,\'EXECUTE\')', (role,signature))
            if cur.fetchone() != (allowed,):
                raise RuntimeError('Unexpected auth function privilege')
    cur.execute("""SELECT permissive, roles, cmd FROM pg_catalog.pg_policies
      WHERE schemaname='storage' AND tablename='objects' AND policyname='jc_private_documents_closed'""")
    row = cur.fetchone()
    if not row or row[0]!='RESTRICTIVE' or list(row[1])!=['public'] or row[2]!='ALL':
        raise RuntimeError('Private storage guard missing')
    cur.execute("SELECT relrowsecurity FROM pg_catalog.pg_class WHERE oid='storage.objects'::regclass")
    if cur.fetchone() != (True,):
        raise RuntimeError('Storage RLS not enabled')
    cur.execute("SELECT public FROM storage.buckets WHERE id='jc-private-documents'")
    bucket = cur.fetchone()
    if bucket is not None and bucket != (False,):
        raise RuntimeError('Private document bucket is public')
    return True


def migration_data_v2():
    sql=PATH.read_text(encoding='utf-8')
    return sql,hashlib.sha256(sql.encode('utf-8')).hexdigest()


def migrate_auth():
    sql,checksum=migration_data_v2()
    _,v1_checksum=migration_data()
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute("SET LOCAL lock_timeout = '10s'")
            cur.execute("SET LOCAL statement_timeout = '45s'")
            cur.execute('SELECT pg_advisory_xact_lock(536198241)')
            verify_schema(cur,v1_checksum)
            cur.execute('SELECT checksum FROM jc_cloud.schema_migrations WHERE version=%s',(VERSION,))
            existing=cur.fetchone()
            if existing is None:
                cur.execute(sql,prepare=False)
                cur.execute('INSERT INTO jc_cloud.schema_migrations(version,checksum) VALUES (%s,%s)',(VERSION,checksum))
            elif existing!=(checksum,):
                raise RuntimeError('Existing auth migration checksum mismatch')
            verify_auth_schema(cur,checksum)
    print('PASS: auth profile functions verified; private storage access closed.',flush=True)
