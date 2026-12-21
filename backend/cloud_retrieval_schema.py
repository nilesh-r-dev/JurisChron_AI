"""Deploy v5 additively, preserving all previous migration checksums."""
import hashlib
from pathlib import Path
from backend.cloud_schema import connect_database,migration_data,verify_schema
from backend.cloud_workspace_schema import verify_workspace
from backend.cloud_auth_schema import verify_auth_schema,migration_data_v2,verify_fn

PATH=Path(__file__).with_name('cloud_retrieval_v5.sql')
WRITER='jc_auth_internal.jc_store_extracted(uuid,uuid,uuid,text,text,jsonb)'

def migration_data_v5():
    sql=PATH.read_text(encoding='utf-8')
    return sql,hashlib.sha256(sql.encode('utf-8')).hexdigest()

def verify_retrieval(cur):
    cur.execute('SELECT checksum FROM jc_cloud.schema_migrations WHERE version=5')
    if cur.fetchone()!=(migration_data_v5()[1],):raise RuntimeError('Retrieval checksum mismatch')
    verify_fn(cur,'public.jc_search_case(uuid,text,boolean)',False)
    verify_fn(cur,'jc_auth_internal.jc_search_case(uuid,text,boolean)',True)
    cur.execute('SELECT prosecdef FROM pg_catalog.pg_proc WHERE oid=to_regprocedure(%s)',(WRITER,))
    if cur.fetchone()!=(False,):raise RuntimeError('Unsafe index writer')
    for role in ('anon','authenticated','service_role'):
        cur.execute("SELECT has_function_privilege(%s,%s,'EXECUTE')",(role,WRITER))
        if cur.fetchone()!=(False,):raise RuntimeError('Unexpected index write privilege')
    return True

def migrate_retrieval():
    sql,digest=migration_data_v5()
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute("SET LOCAL lock_timeout='10s'")
            cur.execute("SET LOCAL statement_timeout='45s'")
            cur.execute('SELECT pg_advisory_xact_lock(536198241)')
            verify_schema(cur,migration_data()[1]);verify_auth_schema(cur,migration_data_v2()[1],workspace=True);verify_workspace(cur)
            cur.execute('SELECT checksum FROM jc_cloud.schema_migrations WHERE version=5')
            existing=cur.fetchone()
            if existing is None:
                cur.execute(sql,prepare=False)
                cur.execute('INSERT INTO jc_cloud.schema_migrations(version,checksum) VALUES(5,%s)',(digest,))
            elif existing!=(digest,):raise RuntimeError('Retrieval migration checksum mismatch')
            verify_retrieval(cur)
    print('PASS: private retrieval schema v5 verified.',flush=True)
