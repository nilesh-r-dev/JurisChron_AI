"""Idempotent, transactional cloud schema migration. No local data is imported."""
import hashlib
import os
from pathlib import Path

VERSION = 1
MIGRATION_PATH = Path(__file__).with_name("cloud_workspace_v1.sql")
PROTECTED_TABLES = {
    "profiles", "workspace_admins", "cases", "documents", "document_chunks",
    "sessions", "turns", "feedback", "knowledge_sources", "knowledge_chunks",
}
EXTERNAL_ROLES = ("anon", "authenticated", "service_role")


def connect_database():
    import psycopg
    host = os.environ["JC_DB_HOST"].strip()
    user = os.environ["JC_DB_USER"].strip()
    password = os.environ["JC_DB_PASSWORD"]
    if not host.endswith(".pooler.supabase.com") or not user or not password:
        raise ValueError("Invalid cloud database settings")
    return psycopg.connect(
        host=host, port=5432, dbname="postgres", user=user, password=password,
        sslmode="verify-full",
        sslrootcert=os.environ.get("JC_DB_CA_FILE", "system"),
        connect_timeout=5, application_name="jurischron-cloud",
    )


def migration_data():
    sql = MIGRATION_PATH.read_text(encoding="utf-8")
    return sql, hashlib.sha256(sql.encode("utf-8")).hexdigest()


def verify_schema(cur, checksum):
    cur.execute("SELECT checksum FROM jc_cloud.schema_migrations WHERE version=%s", (VERSION,))
    if cur.fetchone() != (checksum,):
        raise RuntimeError("Migration version or checksum mismatch")
    cur.execute("""
        SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity
        FROM pg_catalog.pg_class c
        JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='jc_cloud' AND c.relkind='r'
    """)
    protected = {name for name, rls, forced in cur.fetchall() if rls and forced}
    if not PROTECTED_TABLES.issubset(protected):
        raise RuntimeError("Workspace protection check failed")
    for role in EXTERNAL_ROLES:
        cur.execute("SELECT has_schema_privilege(%s,'jc_cloud','USAGE')", (role,))
        if cur.fetchone() != (False,):
            raise RuntimeError("Unexpected external schema access")
    return True


def migrate():
    sql, checksum = migration_data()
    # Serialize startup migrations. The transaction rolls back all DDL on failure.
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute("SET LOCAL lock_timeout = '10s'")
            cur.execute("SET LOCAL statement_timeout = '45s'")
            cur.execute("SELECT pg_advisory_xact_lock(536198241)")
            cur.execute("CREATE SCHEMA IF NOT EXISTS jc_cloud")
            cur.execute("REVOKE ALL ON SCHEMA jc_cloud FROM PUBLIC, anon, authenticated, service_role")
            cur.execute("""CREATE TABLE IF NOT EXISTS jc_cloud.schema_migrations (
                version integer PRIMARY KEY, checksum text NOT NULL,
                applied_at timestamptz NOT NULL DEFAULT now()
            )""")
            cur.execute("SELECT checksum FROM jc_cloud.schema_migrations WHERE version=%s", (VERSION,))
            existing = cur.fetchone()
            if existing is None:
                cur.execute(sql, prepare=False)
                cur.execute("INSERT INTO jc_cloud.schema_migrations(version,checksum) VALUES (%s,%s)",
                            (VERSION, checksum))
                cur.execute("REVOKE ALL ON jc_cloud.schema_migrations FROM PUBLIC, anon, authenticated, service_role")
            elif existing != (checksum,):
                raise RuntimeError("Existing migration checksum does not match")
            verify_schema(cur, checksum)
    print("PASS: JurisChron cloud schema v1 verified; 10 protected tables; external access closed.", flush=True)


if __name__ == "__main__":
    try:
        migrate()
    except Exception as exc:
        # Avoid printing connection strings or arbitrary database exception text.
        from backend.cloud_check import failure_category
        print("Cloud schema migration stopped: " + failure_category(exc), flush=True)
        raise SystemExit(1)
