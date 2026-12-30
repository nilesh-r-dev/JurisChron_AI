"""Owner-only document management migration, applied after private retrieval."""
import hashlib
from pathlib import Path
from backend.cloud_schema import connect_database,migration_data,verify_schema
from backend.cloud_workspace_schema import verify_workspace
from backend.cloud_retrieval_schema import verify_retrieval
from backend.cloud_auth_schema import verify_fns

PATH=Path(__file__).with_name('cloud_documents_v7.sql')

def migration_data_v7():
    sql=PATH.read_text(encoding='utf-8')
    return sql,hashlib.sha256(sql.encode('utf-8')).hexdigest()

def verify_documents(cur):
    cur.execute('SELECT checksum FROM jc_cloud.schema_migrations WHERE version=7')
    if cur.fetchone()!=(migration_data_v7()[1],):raise RuntimeError('Document management checksum mismatch')
    verify_fns(cur,{'jc_auth_internal.'+fn:True for fn in
        ('jc_storage_deletable(text)','jc_storage_insertable(text)')})
    cur.execute("""SELECT policyname,permissive,roles,cmd,qual,with_check FROM pg_catalog.pg_policies
       WHERE schemaname='storage' AND tablename='objects'
         AND policyname IN ('jc_private_documents_no_delete','jc_private_documents_delete','jc_private_documents_insert_guard')""")
    policies={row[0]:row[1:] for row in cur.fetchall()}
    for name,mode,cmd,fn in (
        ('jc_private_documents_no_delete','RESTRICTIVE','DELETE','jc_storage_deletable'),
        ('jc_private_documents_delete','PERMISSIVE','DELETE','jc_storage_deletable'),
        ('jc_private_documents_insert_guard','RESTRICTIVE','INSERT','jc_storage_insertable')):
        row=policies.get(name)
        if not row or row[0]!=mode or list(row[1])!=['authenticated'] or row[2]!=cmd or fn not in (row[3] or row[4] or ''):
            raise RuntimeError('Unsafe document management storage policy')
    cur.execute("""SELECT data_type,is_nullable FROM information_schema.columns
       WHERE table_schema='jc_cloud' AND table_name='documents' AND column_name='deletion_pending'""")
    if cur.fetchone()!=('boolean','NO'):raise RuntimeError('Document deletion marker missing')
    return True

def migrate_documents():
    sql,digest=migration_data_v7()
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute("SET LOCAL lock_timeout='10s'")
            cur.execute("SET LOCAL statement_timeout='45s'")
            cur.execute('SELECT pg_advisory_xact_lock(536198241)')
            verify_schema(cur,migration_data()[1]);verify_workspace(cur);verify_retrieval(cur)
            cur.execute('SELECT checksum FROM jc_cloud.schema_migrations WHERE version=7')
            existing=cur.fetchone()
            if existing is None:
                cur.execute(sql,prepare=False)
                cur.execute('INSERT INTO jc_cloud.schema_migrations(version,checksum) VALUES(7,%s)',(digest,))
            elif existing!=(digest,):raise RuntimeError('Document management migration checksum mismatch')
            verify_documents(cur)
    print('PASS: owner-only document management and private storage guards verified.',flush=True)
