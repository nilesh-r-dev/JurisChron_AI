"""Transactional migration and verification for private case/file APIs."""
import hashlib
from pathlib import Path
from backend.cloud_schema import connect_database, migration_data, verify_schema
from backend.cloud_auth_schema import migration_data_v2,verify_auth_schema,verify_fns

PATH=Path(__file__).with_name('cloud_workspace_v4.sql')
IMAGE_MIGRATION=Path(__file__).with_name('cloud_images_v6.sql')
BASE_MEDIA={'application/pdf','application/vnd.openxmlformats-officedocument.wordprocessingml.document','text/plain'}
IMAGE_MEDIA={'image/jpeg','image/png','image/webp'}
FUNCTIONS=('jc_list_cases()','jc_create_case(text)','jc_list_documents(uuid)','jc_reserve_document(uuid,text,integer,text,text)','jc_get_document(uuid)')
POLICIES={
    'jc_private_documents_anon_closed':('RESTRICTIVE','anon','ALL'),
    'jc_private_documents_owner_guard':('RESTRICTIVE','authenticated','ALL'),
    'jc_private_documents_no_update':('RESTRICTIVE','authenticated','UPDATE'),
    'jc_private_documents_no_delete':('RESTRICTIVE','authenticated','DELETE'),
    'jc_private_documents_read':('PERMISSIVE','authenticated','SELECT'),
    'jc_private_documents_insert':('PERMISSIVE','authenticated','INSERT'),
}
def migration_data_v4():
    sql=PATH.read_text(encoding='utf-8')
    return sql,hashlib.sha256(sql.encode('utf-8')).hexdigest()

def image_migration_data():
    sql=IMAGE_MIGRATION.read_text(encoding='utf-8')
    return sql,hashlib.sha256(sql.encode('utf-8')).hexdigest()

def verify_workspace(cur):
    cur.execute('SELECT checksum FROM jc_cloud.schema_migrations WHERE version=4')
    if cur.fetchone()!=(migration_data_v4()[1],): raise RuntimeError('Workspace migration checksum mismatch')
    cur.execute('SELECT checksum FROM jc_cloud.schema_migrations WHERE version=6')
    if cur.fetchone()!=(image_migration_data()[1],): raise RuntimeError('Image migration checksum mismatch')
    expected = {'public.'+name:False for name in FUNCTIONS}
    expected.update({'jc_auth_internal.'+name:True for name in FUNCTIONS})
    expected['jc_auth_internal.jc_storage_allowed(text)']=True
    verify_fns(cur,expected)
    cur.execute("SELECT policyname,permissive,roles,cmd FROM pg_catalog.pg_policies WHERE schemaname='storage' AND tablename='objects'")
    found={name:(perm,roles[0],cmd) for name,perm,roles,cmd in cur.fetchall() if len(roles)==1}
    if any(found.get(name)!=expected for name,expected in POLICIES.items()):
        raise RuntimeError('Unexpected private file policy')
    cur.execute("SELECT public,file_size_limit,allowed_mime_types FROM storage.buckets WHERE id='jc-private-documents'")
    bucket=cur.fetchone()
    if not bucket or bucket[0] or not bucket[1] or bucket[1]>10485760 or set(bucket[2] or []) not in (BASE_MEDIA,BASE_MEDIA|IMAGE_MEDIA):
        raise RuntimeError('Private document bucket settings unsafe')
    cur.execute("SELECT relrowsecurity FROM pg_catalog.pg_class WHERE oid='storage.objects'::regclass")
    if cur.fetchone()!=(True,): raise RuntimeError('Storage RLS disabled')
    return True

def migrate_workspace():
    sql,checksum=migration_data_v4()
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute("SET LOCAL lock_timeout='10s'")
            cur.execute("SET LOCAL statement_timeout='45s'")
            cur.execute('SELECT pg_advisory_xact_lock(536198241)')
            verify_schema(cur,migration_data()[1])
            cur.execute('SELECT checksum FROM jc_cloud.schema_migrations WHERE version=4')
            existing=cur.fetchone()
            verify_auth_schema(cur,migration_data_v2()[1],workspace=existing is not None)
            if existing is None:
                cur.execute(sql,prepare=False)
                cur.execute('INSERT INTO jc_cloud.schema_migrations(version,checksum) VALUES(4,%s)',(checksum,))
            elif existing!=(checksum,): raise RuntimeError('Workspace checksum mismatch')
            image_sql,image_checksum=image_migration_data()
            cur.execute('SELECT checksum FROM jc_cloud.schema_migrations WHERE version=6')
            existing_images=cur.fetchone()
            if existing_images is None:
                cur.execute(image_sql,prepare=False)
                cur.execute('INSERT INTO jc_cloud.schema_migrations(version,checksum) VALUES(6,%s)',(image_checksum,))
            elif existing_images!=(image_checksum,): raise RuntimeError('Image migration checksum mismatch')
            verify_workspace(cur)
    print('PASS: private case and document APIs verified; quota and storage guards installed.',flush=True)
