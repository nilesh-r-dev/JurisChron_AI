# JurisChron AI cloud deployment — stage 1

This branch is an infrastructure connectivity pilot, not the full legal application.
The existing local application and its data are unchanged. Do not submit private
case documents or real user data to the pilot.

## Render (Free web service)

- Branch: `cloud-deployment`
- Root directory: repository root (leave blank)
- Runtime: Python 3
- Build: `pip install -r backend/requirements-cloud.txt`
- Start: `python -m uvicorn backend.cloud_check:app --host 0.0.0.0 --port $PORT --no-access-log`
- Health check: `/healthz`
- Auto-deploy: off until the next stage has been reviewed

Create a new service rather than modifying another project.

## Supabase

In the project dashboard choose Connect, then Session pooler. Use the displayed
IPv4-compatible host and user. Configure these values in Render Environment:

- `JC_DB_HOST`: pooler host only
- `JC_DB_USER`: pooler username only
- `JC_DB_PASSWORD`: raw database password (never commit or share it)
- Optional `JC_DB_CA_FILE`: path to the Supabase root CA file if system trust
  does not validate the pooler's certificate. Download the certificate from
  Supabase and put it in Render Secret Files, then use its mounted path.

The pilot requires certificate and hostname verification. Do not disable TLS
verification when troubleshooting. Use a dedicated limited database role for
application traffic before deploying full functionality.

## Verification

Open the Render URL followed by /healthz and /readyz. The first should return
`{"status":"ok"}`; the second should report database connected. The database
probe only runs SELECT 1 and never creates or modifies tables.

Next stages: persistent account/session data, private workspace storage, retrieval,
cloud model integration and authentication, then the Vercel frontend. The original
SQLite and local Ollama paths are not cloud-ready and must not be exposed as-is.
