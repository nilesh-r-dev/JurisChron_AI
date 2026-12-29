"""Cloud authentication migration, separate from immutable v1."""
import hashlib
from pathlib import Path
from backend.cloud_schema import connect_database, migration_data, verify_schema

VERSION = 2
PATH = Path(__file__).with_name('cloud_auth_v2.sql')
FUNCTIONS = ('jc_get_profile()', 'jc_save_profile(text,integer,text)')
V3_PATH = Path(__file__).with_name('cloud_auth_v3.sql')


def verify_fn(cur, signature, definer):
    # Keep the same configuration and privilege checks in one round trip.
    cur.execute("""SELECT p.prosecdef, p.proconfig,
        has_function_privilege('anon',p.oid,'EXECUTE'),
        has_function_privilege('authenticated',p.oid,'EXECUTE'),
        has_function_privilege('service_role',p.oid,'EXECUTE')
        FROM pg_catalog.pg_proc p
        WHERE p.oid=pg_catalog.to_regprocedure(%s)""", (signature,))
    row = cur.fetchone()
    if not row or row[0] != definer or not row[1] or not any(x in ('search_path=""', 'search_path=') for x in row[1]):
        raise RuntimeError('Unsafe auth function configuration')
    if tuple(row[2:]) != (False, True, False):
        raise RuntimeError('Unexpected auth function privilege')


def verify_auth_schema(cur, checksum, hardened=True, workspace=False):
    cur.execute('SELECT checksum FROM jc_cloud.schema_migrations WHERE version=%s', (VERSION,))
    if cur.fetchone() != (checksum,):
        raise RuntimeError('Auth migration checksum mismatch')
    if hardened:
        cur.execute('SELECT checksum FROM jc_cloud.schema_migrations WHERE version=3')
        if cur.fetchone() != (migration_data_v3()[1],):
            raise RuntimeError('Auth hardening migration checksum mismatch')
    for name in FUNCTIONS:
        verify_fn(cur, 'public.'+name, not hardened)
        if hardened:
            verify_fn(cur, 'jc_auth_internal.'+name, True)
    if hardened:
        for role, allowed in [('anon',False),('authenticated',True),('service_role',False)]:
            cur.execute("SELECT has_schema_privilege(%s,'jc_auth_internal','USAGE')", (role,))
            if cur.fetchone() != (allowed,):
                raise RuntimeError('Unexpected private auth schema privilege')
    if not workspace:
        verify_closed_storage(cur)
    return True


def verify_closed_storage(cur):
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


def migration_data_v3():
    sql=V3_PATH.read_text(encoding='utf-8')
    return sql,hashlib.sha256(sql.encode('utf-8')).hexdigest()


def migrate_auth():
    sql,checksum=migration_data_v2()
    sql3,checksum3=migration_data_v3()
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
            cur.execute('SELECT checksum FROM jc_cloud.schema_migrations WHERE version=3')
            existing3=cur.fetchone()
            if existing3 is None:
                verify_auth_schema(cur,checksum,hardened=False)
                cur.execute(sql3,prepare=False)
                cur.execute('INSERT INTO jc_cloud.schema_migrations(version,checksum) VALUES (3,%s)',(checksum3,))
            elif existing3!=(checksum3,):
                raise RuntimeError('Existing hardened auth migration checksum mismatch')
            cur.execute('SELECT 1 FROM jc_cloud.schema_migrations WHERE version=4')
            verify_auth_schema(cur,checksum,workspace=cur.fetchone() is not None)
    print('PASS: auth profile wrappers and active-session checks verified; profile and storage migration checks passed.',flush=True)

