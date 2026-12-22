# Original JurisChron interface on cloud

The cloud build now mounts the existing `frontend/src/App.jsx` and original
sidebar, layout, chat, page components, logo and themes after the existing
Supabase authentication gate. It uses a separate cloud compatibility adapter;
local build authentication and local data are not migrated. All cloud accounts
use private data paths, never the desktop owner routes.

## Core functionality

- Case library and document upload, indexing, private download; support remains
  PDF/DOCX/TXT, selectable text, 10 MB each and existing storage quotas.
- AI chat, private history, rename, delete chat, sources, explicit per-question
  consent for the operator laptop, and feedback. Model generation still needs the
  configured Ollama worker; general AI output is not verified legal advice.
- Actual indexed passages, dated-source timeline, private dashboard and chat
  analytics. No fabricated HTTP performance or duration model metrics.
- Authenticated on-demand PDF report with up to 20 excerpts; Latin-script text
  only. It is not a court finding. Use sample documents only.
- Original settings/theme selector; cloud legal research searches selected
  private case text, not a migrated statutory or judgment corpus.

## Not migrated

Owner-only Learning Studio, shared statutes/judgments and website ingestion,
OCR, original duration model, multilingual standalone test, case/document
deletion, and local case/history databases are not migrated. Existing local
source modules remain in the main branch. Browser voice input remains subject
to the deployed site's restrictive microphone policy. No automatic model
training or cross-account data sharing is enabled.

## Verification

`python -m unittest backend.test_cloud_chat backend.test_cloud_retrieval backend.test_cloud_original`
and `cd frontend && node --test cloud/*.test.js && npm run build:cloud`.
No database migration is introduced by this restoration; the backend uses
existing active-session and ownership checks. The SQL fixture test uses only
synthetic records and rolls back. Deployment order: first compatibility
backend, then cloud frontend. Roll back the frontend to the previous working
deployment if live sign-in or navigation fails. Keep sample data only until
an end-to-end production audit and real Ollama test have been completed.
