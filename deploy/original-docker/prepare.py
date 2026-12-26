"""Private local Docker rehearsal for the original JurisChron application.

Run using the original Windows Python 3.12 virtual environment, from project root.
Only packaging files belong in Git. All staged private data stays on the host.
"""
from __future__ import annotations

import argparse
import ast
from datetime import datetime
import hashlib
import importlib.metadata as metadata
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request

COMPOSE = """services:
  ollama:
    image: ollama/ollama:latest
    environment:
      OLLAMA_HOST: "0.0.0.0:11434"
      OLLAMA_MAX_LOADED_MODELS: "1"
      OLLAMA_NUM_PARALLEL: "1"
    volumes:
      - ./private/ollama-models:/root/.ollama/models
    healthcheck:
      test: ["CMD", "ollama", "list"]
      interval: 10s
      timeout: 10s
      retries: 15
  backend:
    build: ./build/backend
    network_mode: "service:ollama"
    depends_on:
      ollama:
        condition: service_healthy
    environment:
      LOCALAPPDATA: /runtime/appdata
      JC_PUBLIC_ORIGIN: http://127.0.0.1:5173
      PYTHONUNBUFFERED: "1"
    volumes:
      - ./private/database:/app/database
      - ./private/uploads:/app/backend/uploads
      - ./private/vector_store:/app/backend/vector_store
      - ./private/legal_library:/app/legal_library
      - ./private/judgment_library:/app/judgment_library
      - ./private/models:/app/models
      - ./private/dataset:/app/dataset
      - ./private/appdata:/runtime/appdata
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/auth/status', timeout=5).read()"]
      interval: 10s
      timeout: 8s
      retries: 20
      start_period: 30s
  frontend:
    build: ./build/frontend
    depends_on:
      backend:
        condition: service_healthy
    ports:
      - "127.0.0.1:5173:80"
"""

BACKEND_DOCKERFILE = """FROM python:3.12-slim-bookworm
WORKDIR /app
ENV PYTHONPATH=/app PYTHONDONTWRITEBYTECODE=1
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng libgomp1 libglib2.0-0 libgl1 && rm -rf /var/lib/apt/lists/*
COPY requirements-container.txt /tmp/requirements-container.txt
RUN python -m pip install --no-cache-dir -r /tmp/requirements-container.txt
COPY backend/app /app/backend/app
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
"""

FRONTEND_DOCKERFILE = """FROM node:24-bookworm-slim AS build
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build
FROM nginx:stable-alpine
COPY --from=build /src/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
"""

NGINX = """server {
    listen 80;
    server_name _;
    root /usr/share/nginx/html;
    index index.html;
    client_max_body_size 110m;
    location /api/ {
        proxy_pass http://ollama:8000/;
        proxy_http_version 1.1;
        proxy_set_header Host 127.0.0.1:8000;
        proxy_set_header X-Forwarded-Host $http_host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 900s;
        proxy_send_timeout 900s;
        proxy_buffering off;
    }
    location / {
        try_files $uri $uri/ /index.html;
    }
}
"""

REQUIRED_MODELS = {("jurischron-general", "v3"), ("nomic-embed-text", "latest"),
                   ("llama3.2", "3b")}
KNOWN_REQUIREMENTS = {
    "fastapi", "uvicorn", "python-docx", "python-multipart", "pytesseract",
    "Pillow", "requests", "numpy", "pypdf", "pypdfium2", "httpx",
    "pandas", "scikit-learn", "joblib", "reportlab"
}
WINDOWS_ONLY = {"pywin32", "pypiwin32", "pywin32-ctypes", "winrt", "wmi", "pyreadline3"}
GIB = 1024 ** 3


def run(args, cwd=None, capture=False):
    return subprocess.run(args, cwd=cwd, text=True, check=True,
                          stdout=subprocess.PIPE if capture else None,
                          stderr=subprocess.PIPE if capture else None).stdout


def linked(p: Path) -> bool:
    return p.is_symlink() or (hasattr(p, "is_junction") and p.is_junction())


def check_file(p: Path) -> None:
    if not p.is_file() or linked(p):
        raise RuntimeError(f"Missing or linked file: {p}")


def tree_files(root: Path):
    if not root.is_dir() or linked(root):
        raise RuntimeError(f"Missing or linked folder: {root}")
    for folder, dirs, files in os.walk(root, followlinks=False):
        base = Path(folder)
        kept = []
        for d in dirs:
            if d in {"__pycache__", ".git", "node_modules", ".venv", ".venv312"}:
                continue
            if linked(base / d):
                raise RuntimeError(f"Linked subfolder must be resolved before copying: {base / d}")
            kept.append(d)
        dirs[:] = kept
        for name in files:
            if name.endswith((".pyc", ".pyo")):
                continue
            p = base / name
            check_file(p)
            yield p


def copy_folder_plan(plan, source, destination):
    for p in tree_files(source):
        plan.append((p, destination / p.relative_to(source), None))


def manifest_name(rel: Path) -> str:
    """Turn a named manifest path into the Ollama API model name."""
    if len(rel.parts) != 4:
        raise RuntimeError(f"Unexpected Ollama manifest path: {rel}")
    host, namespace, model, tag = rel.parts
    host = re.sub(r"%3a", ":", host, flags=re.IGNORECASE).lower()
    if host in {"registry.ollama.ai", "ollama.com"}:
        prefix = "" if namespace == "library" else namespace + "/"
    else:
        prefix = host + "/" + namespace + "/"
    return f"{prefix}{model}:{tag}"


def api_model_digests(payload):
    result = {}
    for model in payload["models"]:
        name = model["name"]
        digest = model["digest"].lower().removeprefix("sha256:")
        if not isinstance(name, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise RuntimeError("Invalid model inventory response")
        if name in result and result[name] != digest:
            raise RuntimeError(f"Ambiguous model digest for {name}")
        result[name] = digest
    return result


def live_model_digests():
    """Compare against the running local Ollama if available; never use a remote registry."""
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open("http://127.0.0.1:11434/api/tags", timeout=10) as response:
            return api_model_digests(json.load(response))
    except (OSError, ValueError):
        return None


def model_plan(root: Path, live=None):
    """Preserve legacy AND v2 named manifests and all referenced blobs, byte for byte."""
    blobs = root / "blobs"
    stage = Path("private/ollama-models")
    plan, found, copied_blobs, named = [], {}, set(), {}
    required = {":".join(x) for x in REQUIRED_MODELS}
    if live is not None and not required <= live.keys():
        raise RuntimeError("Running Ollama does not list required original models: " +
                           ", ".join(sorted(required - live.keys())))

    # Newer Ollama writes manifests-v2 (ollama.com); it takes precedence over
    # legacy manifests (registry.ollama.ai). Keep the original relative path.
    for folder in ("manifests", "manifests-v2"):
        directory = root / folder
        if not directory.exists():
            continue
        for p in sorted(tree_files(directory)):
            rel = p.relative_to(directory)
            name = manifest_name(rel)
            if name in named and named[name][0] == folder:
                raise RuntimeError(f"Ambiguous named manifest for {name}")
            named[name] = (folder, p, rel)

    # A running server may expose a model whose named file is not visible to
    # this process. For simple library model names only, use the exact manifest
    # blob identified by the server's full digest, never model weights or a
    # regenerated Modelfile. The original store is not modified.
    if live is not None:
        for name in sorted(live.keys() - named.keys()):
            match = re.fullmatch(r"([a-zA-Z0-9][a-zA-Z0-9._-]*):([a-zA-Z0-9][a-zA-Z0-9._-]*)", name)
            if not match:
                continue
            digest = live[name]
            p = blobs / ("sha256-" + digest)
            if not p.is_file() or linked(p):
                continue
            raw = p.read_bytes()
            if hashlib.sha256(raw).hexdigest() != digest:
                raise RuntimeError(f"Manifest blob does not match running Ollama digest: {name}")
            rel = Path("ollama.com") / "library" / match[1] / match[2]
            named[name] = ("manifests-v2", p, rel)

    def add_blob(digest, size=None):
        if not isinstance(digest, str) or not re.fullmatch(r"sha256:[a-f0-9]{64}", digest):
            raise RuntimeError("Unsupported Ollama blob digest")
        filename = digest.replace(":", "-")
        source = blobs / filename
        check_file(source)
        if size is not None and source.stat().st_size != size:
            raise RuntimeError(f"Incomplete Ollama blob: {filename}")
        if filename not in copied_blobs:
            copied_blobs.add(filename)
            plan.append((source, stage / "blobs" / filename, digest.split(":")[1]))
        return source

    def visit(obj, stack=()):
        if not isinstance(obj, dict):
            raise RuntimeError("Invalid Ollama manifest structure")
        if "manifests" in obj:
            if obj.get("schemaVersion") != 2 or not isinstance(obj["manifests"], list) or not obj["manifests"]:
                raise RuntimeError("Invalid Ollama manifest list")
            for child in obj["manifests"]:
                if not isinstance(child, dict):
                    raise RuntimeError("Invalid Ollama manifest list entry")
                if child.get("digest") and not child.get("config") and not child.get("layers"):
                    digest = child["digest"]
                    if digest in stack or len(stack) >= 8:
                        raise RuntimeError("Cyclic or excessively nested Ollama manifests")
                    source = add_blob(digest, child.get("size"))
                    raw = source.read_bytes()
                    if hashlib.sha256(raw).hexdigest() != digest.split(":")[1]:
                        raise RuntimeError("Manifest reference digest does not match")
                    visit(json.loads(raw), stack + (digest,))
                else:
                    visit(child, stack)
            return
        if obj.get("schemaVersion") != 2 or not isinstance(obj.get("layers"), list):
            raise RuntimeError("Unsupported Ollama manifest")
        config = obj.get("config")
        if not isinstance(config, dict):
            raise RuntimeError("Missing Ollama manifest config")
        for item in [config, *obj["layers"]]:
            add_blob(item["digest"], item.get("size"))

    for name, (folder, p, rel) in sorted(named.items()):
        raw = p.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if live is not None and live.get(name) != digest:
            raise RuntimeError(f"Model file does not match running Ollama digest: {name}")
        if folder == "manifests-v2":
            # V2 stores the manifest document itself in the content-addressed blob store.
            add_blob("sha256:" + digest, len(raw))
        found[name] = digest
        plan.append((p, stage / folder / rel, digest))
        visit(json.loads(raw))
        print(f"Verified named model: {name} ({folder}, {digest[:12]})", flush=True)

    missing = required - found.keys()
    if missing:
        raise RuntimeError("Required installed model manifests missing: " + ", ".join(sorted(missing)))
    if live is not None and live.keys() != found.keys():
        raise RuntimeError("Model names differ between Ollama and on-disk manifests: " +
                           ", ".join(sorted(live.keys() ^ found.keys())))
    return plan, found


def source_plan(root):
    files = run(["git", "ls-files", "-z", "--", "backend/app", "frontend/src",
                 "frontend/public", "frontend/package.json",
                 "frontend/package-lock.json", "frontend/index.html",
                 "frontend/vite.config.js", "frontend/vite.config.ts"], root, True)
    plan = []
    for rel in files.split("\0"):
        if not rel:
            continue
        p = Path(rel)
        if p.parts[0] == "backend":
            if p.suffix != ".py" or p.name == "main_backup.py" or "-Nilesh" in p.name:
                continue
            dest = Path("build/backend") / p
        else:
            # Only tracked source/public assets and the package/build files.
            if any(x.startswith(".env") or x in {".git", "node_modules"} for x in p.parts):
                raise RuntimeError(f"Unexpected tracked environment file: {p}")
            dest = Path("build/frontend").joinpath(*p.parts[1:])
        source = root / p
        check_file(source)
        plan.append((source, dest, None))
    expected = {"build/backend/backend/app/main.py", "build/frontend/package.json",
                "build/frontend/package-lock.json", "build/frontend/index.html"}
    if not expected <= {str(x[1].as_posix()) for x in plan}:
        raise RuntimeError("Tracked original backend or frontend source is incomplete.")
    return plan


def lock_requirements(python_files):
    """Pin used distributions to versions installed in the actual working venv."""
    mapping = metadata.packages_distributions()
    names = set(KNOWN_REQUIREMENTS)
    opt_missing = set()
    for source in python_files:
        tree = ast.parse(source.read_text(encoding="utf-8-sig"), filename=str(source))
        imports = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(x.name.split(".")[0] for x in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                imports.add(node.module.split(".")[0])
        for name in imports - set(sys.stdlib_module_names):
            if name in {"backend", "judgment_library", "legal_library", "__future__"}:
                continue
            if name not in mapping:
                opt_missing.add(name)
            for dist in mapping.get(name, []):
                if dist.lower() not in WINDOWS_ONLY:
                    names.add(dist)
    versions = {}
    for name in sorted(names, key=str.lower):
        normalized = re.sub(r"[-_.]+", "-", name).lower()
        try:
            version = metadata.version(name)
        except metadata.PackageNotFoundError:
            if name in KNOWN_REQUIREMENTS:
                raise RuntimeError(f"Original .venv312 is missing required package: {name}")
            continue
        versions[normalized] = version
    return "\n".join(f"{k}=={v}" for k, v in sorted(versions.items())) + "\n", sorted(opt_missing)


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")


def ensure_port_free():
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", 5173))
        except OSError as exc:
            raise RuntimeError("Port 5173 is busy. Stop the original LOCAL frontend; do not stop your online site.") from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare-only", action="store_true", help="Copy and configure, but do not build/start.")
    parser.add_argument("--preview", action="store_true", help="Check source, model files and copy size; do not write.")
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12):
        raise RuntimeError("Run this using the original .venv312 Python 3.12 executable.")
    root = Path.cwd().resolve()
    appdata = Path(os.environ["LOCALAPPDATA"]) / "JurisChron_AI"
    ollama = Path(os.environ.get("OLLAMA_MODELS") or str(Path.home() / ".ollama" / "models"))
    target_parent = Path.home() / "JurisChron_Docker"
    target = target_parent / datetime.now().strftime("original-%Y%m%d-%H%M%S-%f")
    print("JurisChron — ORIGINAL application, private local Docker rehearsal", flush=True)
    print("Cloudflare, Vercel, Render, Supabase and your existing project are not modified.")
    run(["docker", "info", "--format", "{{.ServerVersion}}"], capture=True)
    ensure_port_free()
    plan = source_plan(root)
    for source, dest in [
        (root / "database", "database"),
        (root / "backend/uploads", "uploads"),
        (root / "backend/vector_store", "vector_store"),
        (root / "legal_library", "legal_library"),
        (root / "judgment_library", "judgment_library"),
        (root / "models", "models"),
        (appdata, "appdata/JurisChron_AI"),
    ]:
        copy_folder_plan(plan, source, Path("private") / dest)
    for rel in ("dataset/processed/training_data.csv", "dataset/processed/testing_data.csv"):
        check_file(root / rel)
        plan.append((root / rel, Path("private") / rel, None))
    live = live_model_digests()
    if live is None:
        print("Local Ollama API not reachable; source manifests will still be hash-checked.")
    models, model_digests = model_plan(ollama, live)
    model_names = sorted(model_digests)
    plan.extend(models)
    python_files = [src for src, dest, _ in plan
                    if src.suffix == ".py" and
                    (dest.as_posix().startswith("build/backend/") or
                     dest.as_posix().startswith("private/judgment_library/"))]
    reqs, unknown_imports = lock_requirements(python_files)
    total = sum(p.stat().st_size for p, _, _ in plan)
    free = shutil.disk_usage(Path.home()).free
    print(f"Project revision: {run(['git', 'rev-parse', '--short', 'HEAD'], root, True).strip()}")
    print(f"Installed Ollama models to copy: {', '.join(model_names)}")
    print(f"Copy size: {total/GIB:.2f} GiB | drive free: {free/GIB:.2f} GiB")
    print(f"Separate destination: {target}")
    if unknown_imports:
        print("Unmapped optional/local imports (Linux runtime still needs testing): " + ", ".join(unknown_imports))
    if free < total + 8 * GIB:
        raise RuntimeError("Not enough disk space for a separate copy plus at least 8 GiB of build headroom.")
    if args.preview:
        print("PREVIEW COMPLETE — nothing copied or started.")
        return
    print("Close the original LOCAL JurisChron backend, frontend and Learning Studio now.")
    print("This copies personal data and model files to a private folder on this laptop only.")
    if input("Type COPY to confirm all local JurisChron writers are stopped: ").strip() != "COPY":
        print("Cancelled. No files copied.")
        return
    target.mkdir(parents=True, exist_ok=False)
    (target / "private").mkdir()
    # Do not accidentally turn the private staging folder into a Git/Docker build context.
    write(target / ".gitignore", "/private/\n")
    write(target / ".dockerignore", "private\n")
    for dirname in ["database", "uploads", "vector_store", "legal_library", "judgment_library",
                    "models", "dataset", "appdata/JurisChron_AI", "ollama-models"]:
        (target / "private" / dirname).mkdir(parents=True, exist_ok=True)
    for index, (src, rel, digest) in enumerate(plan, 1):
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        if digest is not None:
            with dest.open("rb") as f:
                copied_digest = hashlib.file_digest(f, "sha256").hexdigest()
            if copied_digest != digest:
                raise RuntimeError(f"Model or manifest copy verification failed: {src.name}")
        if index == len(plan) or index % 100 == 0 or digest is not None:
            print(f"Copied {index}/{len(plan)} files", flush=True)
    # Change only the copied source's platform-specific OCR executable.
    copied_main = target / "build/backend/backend/app/main.py"
    source = copied_main.read_text(encoding="utf-8-sig")
    original = 'pytesseract.pytesseract.tesseract_cmd = r"D:\\tesseract\\tesseract.exe"'
    if source.count(original) != 1:
        raise RuntimeError("Original OCR assignment differs; staged copy retained, not started.")
    write(copied_main, source.replace(original, 'pytesseract.pytesseract.tesseract_cmd = "/usr/bin/tesseract"', 1))
    ast.parse(copied_main.read_text(encoding="utf-8"))
    write(target / "compose.yaml", COMPOSE)
    write(target / "build/backend/Dockerfile", BACKEND_DOCKERFILE)
    write(target / "build/backend/requirements-container.txt", reqs)
    write(target / "build/frontend/Dockerfile", FRONTEND_DOCKERFILE)
    write(target / "build/frontend/nginx.conf", NGINX)
    run(["docker", "compose", "config", "--quiet"], target)
    print("PASS: private copy prepared; model blob SHA-256 checks and Compose configuration passed.")
    print(f'Stage: {target}')
    print(f'In PowerShell: cd "{target}"')
    if args.prepare_only:
        print("Start later with: docker compose up -d --build --wait --wait-timeout 300")
        return
    ensure_port_free()
    print("Building Docker images and starting local containers; this can take several minutes.", flush=True)
    run(["docker", "compose", "up", "-d", "--build", "--wait", "--wait-timeout", "300"], target)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for attempt in range(10):
        try:
            with opener.open("http://127.0.0.1:5173/api/auth/status", timeout=10) as response:
                result = json.load(response)
            if result.get("local_origin") != "http://127.0.0.1:5173":
                raise RuntimeError("Unexpected authentication origin")
            with opener.open("http://127.0.0.1:5173/", timeout=10) as response:
                if response.status != 200:
                    raise RuntimeError("Frontend did not return HTTP 200")
            print("PASS: frontend and authentication endpoint respond at the expected local origin.")
            break
        except (OSError, ValueError, RuntimeError) as exc:
            if attempt == 9:
                raise RuntimeError("Containers started but local HTTP check failed; inspect compose logs.") from exc
            time.sleep(3)
    verification = run(["docker", "compose", "exec", "-T", "backend", "python", "-c",
                        "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:11434/api/tags', timeout=10).read().decode())"],
                       target, True)
    if api_model_digests(json.loads(verification)) != model_digests:
        raise RuntimeError("Docker Ollama inventory/digests differ from the original. Do not use the staged model until checked.")
    print("PASS: all Docker Ollama model names and full SHA-256 manifest digests match the original.")
    run(["docker", "compose", "exec", "-T", "ollama", "ollama", "list"], target)
    print("Open http://127.0.0.1:5173 in your browser.")
    print("Test original login, case list, document, chat, report, OCR, Learning Studio and duration prediction.")
    print("The model's inference and all modules are not yet validated. This is NOT an internet deployment.")
    print("Stop the rehearsal: docker compose stop (from the staging folder).")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nCancelled. Original laptop files were not edited.")
        sys.exit(1)
    except Exception as exc:
        print(f"STOPPED: {type(exc).__name__}: {exc}")
        print("Original project and cloud were not edited. If a stage was created, keep it for inspection.")
        sys.exit(1)
