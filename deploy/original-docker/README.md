# Original JurisChron: private Docker rehearsal

This is an additive, local-only packaging tool based on the original application
revision fec6629. It leaves the source checkout, existing local data, Vercel,
Render and Supabase untouched. It is not an online hosting service.

## Start on Windows

Close the original local JurisChron backend, Vite frontend, Learning Studio and
any active Ollama model downloads before copying. Docker Desktop must be running.
Use the existing Python 3.12 environment, not a new environment.

From the original checkout in PowerShell:

```powershell
git fetch origin original-docker-rehearsal
git restore --source=origin/original-docker-rehearsal -- deploy/original-docker
& ".\.venv312\Scripts\python.exe" deploy\original-docker\prepare.py
```

Read the copy size and destination, then type COPY. For a read-only estimate,
append --preview; to copy and validate Compose without building, append
--prepare-only. The script reads installed model files, so the Windows Ollama
server does not need to be running. It copies all installed manifests and
referenced blobs rather than downloading or substituting a model.

The new private staging directory under your home folder contains three services:
the original React frontend, original FastAPI backend and an Ollama server.
Persistent documents, SQLite records, AppData, indexes, datasets and model files
are bind mounts outside both build contexts. The original requirements are
augmented and pinned using the installed versions in the working venv.
The copied main.py alone receives the Linux Tesseract executable path.
CPU inference is used initially; the Docker image uses the official Ollama
latest tag, not necessarily the exact Windows Ollama runtime version.

The site is bound to http://127.0.0.1:5173 only. Do not expose it through a
public tunnel or publish its private data folder or container images.
This is a separate rehearsal, not a replacement for the existing cloud site.
Never commit the staging folder, databases, user accounts, credentials or model
blobs to GitHub. The copy may occupy many gigabytes.

## Validate

After the launcher reports the local origin is ready, sign in with your
original account and check the original case list, document downloads,
case-specific chat, follow-up questions, PDF generation, OCR, legal and
judgment libraries, Learning Studio and the duration model. Check custom
model output and source references against the original application.
Windows absolute paths in saved records, optional dependencies, Google login
configuration, external integrations and Linux model compatibility may require
additional fixes in the staged copy. The script does not assert those features
work before testing.

From the printed staging directory:

```powershell
docker compose ps
docker compose logs --tail 100 backend
docker compose exec -T ollama ollama list
docker compose stop
```

Do not use `docker compose down -v` or delete your original data to troubleshoot.
If a build fails, preserve the staging directory and inspect the error.
The actual online deployment will require a remote Docker host that can run
the original inference model, persistent private storage, HTTPS and a security
review. Docker Desktop alone cannot run your application while your laptop is off.
