"""Cloud deployment stage 2: liveness and private workspace schema verification."""
import asyncio
import logging
from contextlib import asynccontextmanager
import threading
import time

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from backend.cloud_schema import connect_database, migrate, migration_data, verify_schema
from backend.cloud_auth_schema import migrate_auth, migration_data_v2, verify_auth_schema
from backend.cloud_auth import router as auth_router, config as auth_config
from backend.cloud_workspace_schema import migrate_workspace, verify_workspace
from backend.cloud_workspace import router as workspace_router
from backend.cloud_retrieval_schema import migrate_retrieval,verify_retrieval
from backend.cloud_documents_schema import migrate_documents,verify_documents
from backend.cloud_document_actions import router as document_actions_router
from backend.cloud_retrieval import router as retrieval_router
from backend.cloud_chat import router as chat_router, worker_router, worker_configured
from backend import cloud_qwen as qwen, cloud_shared as shared

from backend.cloud_original import router as original_router
from backend.cloud_learning import router as learning_router
from backend.cloud_mail import router as mail_router

LOG = logging.getLogger("jurischron.cloud")
_LOCK = threading.Lock()
_last_check = float("-inf")
_last_ok = False


# Every required immutable migration is still verified before serving requests.
_REQUIRED_VERSIONS = frozenset(range(1, 8))


def verify_all(cur):
    verify_schema(cur, migration_data()[1])
    verify_auth_schema(cur, migration_data_v2()[1], workspace=True)
    verify_workspace(cur)
    verify_retrieval(cur)
    return verify_documents(cur)


def ping_database():
    with connect_database() as conn:
        with conn.cursor() as cur:
            return verify_all(cur)


def verify_existing_installation():
    """Fast path for an already migrated database; missing versions need bootstrap."""
    with connect_database() as conn:
        with conn.cursor() as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            cur.execute("SELECT to_regclass('jc_cloud.schema_migrations')")
            if cur.fetchone() == (None,):
                return False
            cur.execute("SELECT version FROM jc_cloud.schema_migrations")
            if not _REQUIRED_VERSIONS.issubset({row[0] for row in cur.fetchall()}):
                return False
            # A checksum, RLS, grant, bucket or policy mismatch raises; never
            # treat a failed security verification as a successful startup.
            if not verify_all(cur):
                raise RuntimeError("Cloud verification failed")
            return True


def initialize_database():
    global _last_check, _last_ok
    started = time.monotonic()
    if verify_existing_installation():
        LOG.info("Existing cloud schema and security checks passed in %.1fs", time.monotonic() - started)
    else:
        for migration in (migrate, migrate_auth, migrate_workspace, migrate_retrieval, migrate_documents):
            migration()
        if not ping_database():
            raise RuntimeError("Cloud verification failed")
    # The identical readiness checks have just passed. Avoid immediately
    # repeating them on the first readiness request.
    with _LOCK:
        _last_ok = True
        _last_check = time.monotonic()


def failure_category(exc):
    """Return only a fixed category, never a raw exception or credential."""
    state = getattr(exc, "sqlstate", None)
    message = str(exc).lower()
    if isinstance(exc, KeyError) or isinstance(exc, ValueError):
        return "configuration_missing_or_invalid"
    if state in ("28P01", "28000") or any(token in message for token in (
        "password authentication failed", "authentication failed",
        "invalid password", "no password supplied", "password is required"
    )):
        return "authentication_failed"
    if "tenant or user not found" in message or "tenant not found" in message:
        return "pooler_user_not_found"
    if any(token in message for token in (
        "certificate", "sslrootcert", "ssl error", "tls error",
        "sslmode", "ssl connection", "server does not support ssl"
    )):
        return "tls_verification_failed"
    if "timeout" in message or "timed out" in message:
        return "connection_timed_out"
    if any(token in message for token in (
        "could not translate host", "name or service not known",
        "temporary failure in name resolution", "connection refused",
        "network is unreachable", "no route to host"
    )):
        return "network_or_dns_failed"
    if "too many" in message or "connection slots" in message:
        return "connection_limit"
    return "other_database_error"


def check_public_agent():
    # This fixed startup probe reads only the explicitly approved public
    # library, with a read-only transaction and bounded statement timeout.
    from psycopg.rows import dict_row
    def search(query,mode):
        with connect_database() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute("SET TRANSACTION READ ONLY")
                cur.execute("SET LOCAL statement_timeout='4s'")
                return shared.search(cur,query,mode)
    # Exercise the real approved public index and exact answer fallback.
    # No private documents, user data, or additional provider calls.
    prompts=(
        ("Constitution of India — Section Article 21 what is this", "Right to life"),
        ("NSS, 2023 — Section 33", "Duty to report"),
        ("what is this NSS, 2023 — Section 3", "Construction of references"),
        ("NSS, 2023 — Section 35 what is this", "Arrest without a warrant"),
    )
    passed=0
    try:
        for question,expected in prompts:
            sources=search(question,'law')
            plain=shared.chat_answer(question,sources)
            followup=shared.chat_answer(question,sources,'explain more')
            if (sources and expected in plain and '[S' in plain
                    and len(followup)>len(plain) and expected in followup):
                passed+=1
        if passed==len(prompts):
            LOG.info("PASS: Public provision reference and explanation check (4/4; follow-ups verified).")
        else:
            LOG.warning("Public provision reference and explanation check incomplete (%d/4).",passed)
    except Exception as exc:
        LOG.warning("Public provision reference and explanation check unavailable: %s",type(exc).__name__)
    qwen.verify_agent_inference(search)


@asynccontextmanager
async def lifespan(_app):
    # Cloud schema bootstrap is idempotent.
    # Fail closed if the transactional migration or permissions check fails.
    try:
        await asyncio.to_thread(initialize_database)
    except Exception as exc:
        category = failure_category(exc)
        state = getattr(exc, "sqlstate", None)
        if isinstance(state, str) and len(state) == 5 and state.isalnum():
            category += " [" + state + "]"
        LOG.error("Cloud migration failed: %s", category)
        raise RuntimeError("Cloud migration failed: " + category) from None
    # Probe asynchronously so an AI provider outage never blocks the database or sign-in.
    if qwen.configured():
        threading.Thread(target=check_public_agent, name='hosted-ai-check', daemon=True).start()
    yield


app = FastAPI(title="JurisChron cloud schema", docs_url=None,
              redoc_url=None, openapi_url=None, lifespan=lifespan)
app.include_router(auth_router)
app.include_router(workspace_router)
app.include_router(retrieval_router)
app.include_router(document_actions_router)
app.include_router(chat_router)
app.include_router(worker_router)
app.include_router(original_router)
app.include_router(learning_router)
app.include_router(mail_router)


def ready():
    global _last_check, _last_ok
    # Cache both outcomes briefly to avoid opening a database session per request.
    with _LOCK:
        if time.monotonic() - _last_check >= 30:
            try:
                _last_ok = bool(ping_database())
            except Exception as exc:
                LOG.warning("Database check failed: %s", failure_category(exc))
                _last_ok = False
            _last_check = time.monotonic()
        return _last_ok


@app.get("/")
def index():
    return {"service": "JurisChron AI", "stage": "private-document-chat",
            "application_ready": False}


@app.get("/healthz")
def health():
    return {"status": "ok"}


@app.get("/readyz")
def readiness():
    ok = ready()
    return JSONResponse(
        {"release": "rag-mixed-questions-v1",
         "database": "connected" if ok else "unavailable",
         "stage": "private-document-chat",
         "schema": "ready" if ok else "unavailable",
         "schema_version": 7 if ok else None,
         "auth_configured": bool(auth_config()),
         "document_storage_ready": bool(ok and auth_config()),
         "document_retrieval_ready": bool(ok and auth_config()),
         "chat_ready": bool(ok and auth_config()),
         "ollama_worker_configured": worker_configured(),
         "ai_provider": qwen.provider(),
         "hosted_ai_configured": qwen.configured(),
         "hosted_ai_verified": qwen.probe_status() == "verified",
         "application_ready": False},
        status_code=200 if ok else 503,
        headers={"Cache-Control": "no-store"},
    )

