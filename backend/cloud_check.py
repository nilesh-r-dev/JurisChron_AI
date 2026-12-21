"""Cloud deployment stage 1: liveness and read-only Postgres connectivity only."""
import logging
import os
import threading
import time

from fastapi import FastAPI
from fastapi.responses import JSONResponse

app = FastAPI(title="JurisChron cloud connectivity", docs_url=None,
              redoc_url=None, openapi_url=None)
LOG = logging.getLogger("jurischron.cloud")
_LOCK = threading.Lock()
_last_check = float("-inf")
_last_ok = False


def ping_database():
    # Use separate password input so special characters need no URI escaping.
    # No credentials or connection exception messages are returned or logged.
    import psycopg

    host = os.environ["JC_DB_HOST"].strip()
    user = os.environ["JC_DB_USER"].strip()
    password = os.environ["JC_DB_PASSWORD"]
    if not host.endswith(".pooler.supabase.com") or not user or not password:
        raise ValueError("Invalid cloud database settings")
    with psycopg.connect(
        host=host,
        port=5432,
        dbname="postgres",
        user=user,
        password=password,
        sslmode="verify-full",
        sslrootcert=os.environ.get("JC_DB_CA_FILE", "system"),
        connect_timeout=5,
        application_name="jurischron-connectivity",
    ) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
            return cur.fetchone() == (1,)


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
    return {"service": "JurisChron AI", "stage": "connectivity-only",
            "application_ready": False}


@app.get("/healthz")
def health():
    return {"status": "ok"}


@app.get("/readyz")
def readiness():
    ok = ready()
    return JSONResponse(
        {"database": "connected" if ok else "unavailable",
         "stage": "connectivity-only"},
        status_code=200 if ok else 503,
        headers={"Cache-Control": "no-store"},
    )
