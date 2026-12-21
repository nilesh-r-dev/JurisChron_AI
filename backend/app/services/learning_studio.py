"""Isolated, offline, owner-reviewed knowledge service for JurisChron.

No Ollama calls or model-weight changes. Register only after configuring a
dedicated database path and owner token. Normal chat integration is opt-in.
"""
import csv
import hashlib
import io
import os
import re
import secrets
import sqlite3
import subprocess
import tempfile
import unicodedata
import uuid
import zipfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, Header, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field

MAX_BYTES = 32 * 1024 * 1024
MAX_CHARS = 2_000_000
MAX_PAGES = 500
MAX_OCR_PAGES = 40
ALLOWED = {".pdf", ".docx", ".txt", ".md", ".csv", ".png", ".jpg", ".jpeg", ".webp"}
# Conservative whole-word masking. Original stored text stays intact.
DEFAULT_BLOCKED = ("fuck", "fucking", "shit", "bullshit", "motherfucker",
                   "bitch", "asshole", "madarchod", "bhenchod", "chutiya",
                   "मादरचोद", "बहनचोद", "चूतिया")
STOP = {"the", "a", "an", "of", "is", "are", "what", "which", "how", "why",
        "when", "where", "tell", "me", "about", "please", "explain", "and",
        "or", "do", "does", "did", "in", "to", "for", "this", "that", "it", "on"}


def now():
    return datetime.now(timezone.utc).isoformat()


def normalize_question(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split()).rstrip(" ?!.")


def mask_language(text, blocked=DEFAULT_BLOCKED):
    """Conservative output-only filter; not a complete moderation system."""
    if not blocked:
        return text
    pattern = r"(?<!\w)(?:" + "|".join(re.escape(w) for w in blocked) + r")(?!\w)"
    return re.sub(pattern, lambda m: "*" * len(m.group()), text, flags=re.I)


def terms(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    cleaned = "".join(c if (c.isalnum() or unicodedata.category(c).startswith("M")) else " " for c in text)
    return list(dict.fromkeys(w for w in cleaned.split() if w not in STOP and 1 < len(w) <= 80))[:24]


def chunks(text, size=1200, overlap=120):
    text = " ".join(text.split())
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            boundary = text.rfind(" ", start + size // 2, end)
            if boundary > start:
                end = boundary
        part = text[start:end].strip()
        if part:
            yield part
        if end == len(text):
            break
        start = max(start + 1, end - overlap)
        while start < end and text[start-1] != " ":
            start += 1


def _ocr(image, languages):
    from PIL import Image
    if image.width * image.height > 25_000_000:
        raise ValueError("Image exceeds the OCR pixel limit.")
    with tempfile.TemporaryDirectory() as root:
        file = Path(root) / "page.png"
        image.convert("RGB").save(file)
        try:
            process = subprocess.run(["tesseract", str(file), "stdout", "-l", languages],
                                     capture_output=True, timeout=45, check=True)
        except (FileNotFoundError, subprocess.SubprocessError) as exc:
            raise ValueError("OCR unavailable or failed. Check Tesseract and language packs.") from exc
        return process.stdout.decode("utf-8", errors="replace")


def extract_records(name, data, ocr_languages="eng"):
    """Extract bounded, location-labelled text. Do not silently publish incomplete files."""
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED:
        raise ValueError("Unsupported file type.")
    if not data or len(data) > MAX_BYTES:
        raise ValueError("Empty file or file larger than 32 MiB.")
    records, warnings = [], []
    if ext == ".pdf":
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ValueError("Encrypted PDF: provide an unlocked copy.")
        if len(reader.pages) > MAX_PAGES:
            raise ValueError("Split PDFs larger than 500 pages.")
        pdfium = None
        ocr_count = 0
        try:
            for i, page in enumerate(reader.pages):
                text = page.extract_text() or ""
                if len(text.strip()) < 25:
                    try:
                        if ocr_count >= MAX_OCR_PAGES:
                            raise ValueError("OCR page limit reached")
                        ocr_count += 1
                        if pdfium is None:
                            import pypdfium2
                            pdfium = pypdfium2.PdfDocument(data)
                        pg = pdfium[i]
                        try:
                            w, h = pg.get_size()
                            if w*h*2.25 > 25_000_000:
                                raise ValueError("OCR page exceeds pixel limit")
                            text = _ocr(pg.render(scale=1.5).to_pil(), ocr_languages)
                        finally:
                            pg.close()
                    except Exception:
                        warnings.append(f"Page {i + 1}: no reliable readable text.")
                        continue
                if text.strip():
                    records.append((f"Page {i + 1}", text))
                else:
                    warnings.append(f"Page {i + 1}: empty.")
        finally:
            if pdfium is not None:
                pdfium.close()
    elif ext == ".docx":
        from docx import Document
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if sum(i.file_size for i in archive.infolist()) > 128 * 1024 * 1024:
                raise ValueError("Expanded DOCX exceeds safety limit.")
        doc = Document(io.BytesIO(data))
        records.extend((f"Paragraph {i}", p.text) for i, p in enumerate(doc.paragraphs, 1) if p.text.strip())
        for i, table in enumerate(doc.tables, 1):
            for j, row in enumerate(table.rows, 1):
                records.append((f"Table {i}, row {j}", " | ".join(c.text for c in row.cells)))
        warnings.append("DOCX extraction covers paragraphs and tables, not text in embedded images or every layout element.")
    elif ext in {".png", ".jpg", ".jpeg", ".webp"}:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as img:
            records.append(("Image OCR", _ocr(img, ocr_languages)))
    elif ext == ".csv":
        rows = csv.reader(io.StringIO(data.decode("utf-8-sig")))
        records.extend((f"Row {i}", " | ".join(row)) for i, row in enumerate(rows, 1) if row)
    else:
        records.extend((f"Block {i}", block) for i, block in enumerate(
            re.split(r"\n\s*\n", data.decode("utf-8-sig")), 1) if block.strip())
    if sum(len(t) for _, t in records) > MAX_CHARS:
        raise ValueError("Extracted content exceeds two million characters; split the file.")
    if not any(t.strip() for _, t in records):
        raise ValueError("No readable text found.")
    return records, warnings


class Lesson(BaseModel):
    question: str = Field(min_length=4, max_length=1000)
    answer: str = Field(min_length=1, max_length=15000)
    source_note: str = Field(default="", max_length=2000)


class Decision(BaseModel):
    state: Literal["draft", "private", "published"]
    confirm: bool = False
    replace_existing: bool = False


class Query(BaseModel):
    question: str = Field(min_length=2, max_length=2000)


class Studio:
    def __init__(self, database):
        self.database = Path(database).resolve()
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS ls_documents(
                id TEXT PRIMARY KEY, filename TEXT NOT NULL,
                sha256 TEXT UNIQUE NOT NULL, state TEXT NOT NULL DEFAULT 'draft',
                warnings TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE VIRTUAL TABLE IF NOT EXISTS ls_passages USING fts5(
                document_id UNINDEXED, location UNINDEXED, text, tokenize='unicode61'
            );
            CREATE TABLE IF NOT EXISTS ls_lessons(
                id TEXT PRIMARY KEY, question TEXT NOT NULL, question_key TEXT NOT NULL,
                answer TEXT NOT NULL, source_note TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'draft',
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE UNIQUE INDEX IF NOT EXISTS ls_one_published_answer
                ON ls_lessons(question_key) WHERE state='published';
            CREATE TABLE IF NOT EXISTS ls_audit(
                id INTEGER PRIMARY KEY, item_id TEXT NOT NULL, kind TEXT NOT NULL,
                action TEXT NOT NULL, at TEXT NOT NULL
            );
            """)

    @contextmanager
    def connection(self):
        c = sqlite3.connect(self.database, timeout=20)
        c.row_factory = sqlite3.Row
        try:
            c.execute("PRAGMA foreign_keys=ON")
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()

    def audit(self, c, item_id, kind, action):
        c.execute("INSERT INTO ls_audit(item_id,kind,action,at) VALUES(?,?,?,?)",
                  (item_id, kind, action, now()))

    def ingest(self, name, data, ocr_languages="eng"):
        name = Path(str(name).replace("\\", "/")).name[:250]
        if not name:
            raise ValueError("Missing filename.")
        digest = hashlib.sha256(data).hexdigest()
        with self.connection() as c:
            found = c.execute("SELECT id FROM ls_documents WHERE sha256=?", (digest,)).fetchone()
            if found:
                return {"id": found["id"], "duplicate": True}
        records, warnings = extract_records(name, data, ocr_languages)
        passages = [(loc, chunk) for loc, text in records for chunk in chunks(text)]
        ident = str(uuid.uuid4())
        with self.connection() as c:
            c.execute("BEGIN IMMEDIATE")
            found = c.execute("SELECT id FROM ls_documents WHERE sha256=?", (digest,)).fetchone()
            if found:
                return {"id": found["id"], "duplicate": True}
            c.execute("INSERT INTO ls_documents VALUES(?,?,?,?,?,?,?)",
                      (ident, name, digest, "draft", "\n".join(warnings), now(), now()))
            c.executemany("INSERT INTO ls_passages(document_id,location,text) VALUES(?,?,?)",
                          [(ident, loc, text) for loc, text in passages])
            self.audit(c, ident, "document", "ingested")
        return {"id": ident, "duplicate": False, "passages": len(passages), "warnings": warnings}

    def teach(self, lesson):
        question = lesson.question.strip()
        answer = lesson.answer.strip()
        if not normalize_question(question) or not answer:
            raise ValueError("Question and answer must not be blank.")
        ident = str(uuid.uuid4())
        with self.connection() as c:
            c.execute("INSERT INTO ls_lessons VALUES(?,?,?,?,?,?,?,?)",
                      (ident, question, normalize_question(question), answer,
                       lesson.source_note.strip(), "draft", now(), now()))
            self.audit(c, ident, "lesson", "taught")
        return {"id": ident, "state": "draft"}

    def list_items(self):
        with self.connection() as c:
            documents = [dict(r) for r in c.execute("SELECT * FROM ls_documents ORDER BY created_at DESC LIMIT 500")]
            lessons = [dict(r) for r in c.execute("SELECT * FROM ls_lessons ORDER BY created_at DESC LIMIT 500")]
        return {"documents": documents, "lessons": lessons}

    def document_passages(self, ident, offset=0):
        with self.connection() as c:
            row = c.execute("SELECT * FROM ls_documents WHERE id=?", (ident,)).fetchone()
            if not row:
                raise KeyError("Item not found")
            count = c.execute("SELECT count(*) FROM ls_passages WHERE document_id=?", (ident,)).fetchone()[0]
            passages = [dict(r) for r in c.execute(
                "SELECT rowid,location,text FROM ls_passages WHERE document_id=? ORDER BY rowid LIMIT 25 OFFSET ?",
                (ident, max(0, int(offset))))]
        return {"document": dict(row), "passages": passages, "total": count, "offset": max(0, int(offset))}

    def decide(self, kind, ident, decision):
        table = {"document": "ls_documents", "lesson": "ls_lessons"}.get(kind)
        if not table:
            raise ValueError("Invalid item type.")
        if decision.state == "published" and not decision.confirm:
            raise ValueError("Explicit publication confirmation is required.")
        with self.connection() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute(f"SELECT * FROM {table} WHERE id=?", (ident,)).fetchone()
            if not row:
                raise KeyError("Item not found")
            if kind == "lesson" and decision.state == "published":
                old = c.execute("SELECT id FROM ls_lessons WHERE question_key=? AND state='published' AND id<>?",
                                (row["question_key"], ident)).fetchone()
                if old:
                    if not decision.replace_existing:
                        raise ValueError("A published answer already exists. Explicit replacement is required.")
                    c.execute("UPDATE ls_lessons SET state='private',updated_at=? WHERE id=?", (now(), old["id"]))
                    self.audit(c, old["id"], "lesson", "superseded")
            c.execute(f"UPDATE {table} SET state=?,updated_at=? WHERE id=?",
                      (decision.state, now(), ident))
            self.audit(c, ident, kind, decision.state)
        return {"id": ident, "state": decision.state}

    def delete(self, kind, ident):
        table = {"document": "ls_documents", "lesson": "ls_lessons"}.get(kind)
        if not table:
            raise ValueError("Invalid item type.")
        with self.connection() as c:
            if not c.execute(f"DELETE FROM {table} WHERE id=?", (ident,)).rowcount:
                raise KeyError("Item not found")
            if kind == "document":
                c.execute("DELETE FROM ls_passages WHERE document_id=?", (ident,))
            self.audit(c, ident, kind, "deleted")

    def search(self, question, *, owner=False, limit=8):
        words = terms(question)
        if not words:
            return []
        expression = " OR ".join('"' + w.replace('"', '""') + '"' for w in words)
        with self.connection() as c:
            rows = c.execute("""
                SELECT d.id AS document_id,d.filename,d.sha256,d.state,
                    p.location AS source_reference,p.text,bm25(ls_passages) AS rank
                FROM ls_passages p JOIN ls_documents d ON d.id=p.document_id
                WHERE ls_passages MATCH ? AND (? OR d.state='published')
                ORDER BY rank LIMIT ?
            """, (expression, int(owner), max(1, min(int(limit), 20)))).fetchall()
        sources = []
        for row in rows:
            item = dict(row)
            item.pop("rank", None)
            if not owner:
                original = item["text"]
                item["text"] = mask_language(original)
                item["display_redacted"] = original != item["text"]
            item["citation_id"] = f"K{len(sources) + 1}"
            sources.append(item)
        return sources

    def lookup_published_general(self, question, *, route, case_id=None):
        """Caller MUST already establish genuine unscoped general intent.
        Never use for legal, selected-case, judgment, or medical/financial queries.
        Exact approved match only. Retrieval hits are not automatically answers.
        """
        if route != "general_knowledge" or case_id:
            return None
        with self.connection() as c:
            row = c.execute("SELECT * FROM ls_lessons WHERE question_key=? AND state='published'",
                            (normalize_question(question),)).fetchone()
        if not row:
            return None
        return {"mode": "auto", "action": "learned_knowledge", "status": "ok",
                "answer": mask_language(row["answer"]) + "\n\nOwner-reviewed teaching entry; not independently verified.",
                "sections": [], "sources": [{"citation_id": "K1", "title": "Owner-reviewed teaching entry",
                    "source_reference": mask_language(row["source_note"]) or "Owner teaching chat",
                    "text": mask_language(row["answer"]), "lesson_id": row["id"]}],
                "learning": {"method": "published_exact_match", "lesson_id": row["id"]}}

    def owner_query(self, question):
        with self.connection() as c:
            # Drafts intentionally visible only here. Most recent exact entry.
            row = c.execute("SELECT * FROM ls_lessons WHERE question_key=? ORDER BY updated_at DESC LIMIT 1",
                            (normalize_question(question),)).fetchone()
        if row:
            return {"status": "teaching_entry", "answer": mask_language(row["answer"]),
                    "state": row["state"], "sources": [{"citation_id": "K1", "title": "Teaching entry",
                    "text": row["answer"], "source_reference": row["source_note"] or "Owner lesson"}]}
        sources = self.search(question, owner=True)
        return {"status": "retrieved" if sources else "not_found",
                "answer": "Relevant saved passages for review (not an independently verified answer)." if sources
                          else "No saved knowledge found. Teach an answer or upload a relevant document.",
                "sources": sources}


def register_learning_studio(app, *, database=None, admin_token=None):
    """No changes to existing routes. Returns a Studio for explicit integration.

    Generate a private random token via the deployment's secret manager.
    An absent/weak token disables registration instead of opening admin routes.
    """
    token = admin_token if admin_token is not None else os.environ.get("JC_LEARNING_ADMIN_TOKEN", "")
    if not isinstance(token, str) or len(token) < 32:
        raise RuntimeError("Learning Studio needs a separate random admin token of at least 32 characters.")
    studio = Studio(database or (Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) /
                                "JurisChron_AI" / "learning_studio.db"))

    def authenticate(response: Response, x_learning_token: str = Header(default="")):
        if not secrets.compare_digest(x_learning_token.encode(), token.encode()):
            raise HTTPException(401, "Learning Studio authentication required.", headers={"Cache-Control": "no-store"})
        response.headers["Cache-Control"] = "no-store"

    router = APIRouter(prefix="/learning", dependencies=[Depends(authenticate)])

    def guarded(fn, *args):
        try:
            return fn(*args)
        except KeyError:
            raise HTTPException(404, "Item not found.")
        except ValueError as exc:
            raise HTTPException(400, str(exc))

    @router.get("/health")
    def health():
        return {"status": "ok", "engine": "SQLite FTS5 + exact reviewed answers", "ollama_required": False}

    @router.get("/library")
    def library():
        return studio.list_items()

    @router.post("/documents")
    def upload(file: UploadFile = File(...)):
        data = file.file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise HTTPException(413, "File larger than 32 MiB.")
        try:
            return studio.ingest(file.filename or "unnamed", data, os.environ.get("JC_LEARNING_OCR_LANG", "eng"))
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        except Exception:
            # Avoid returning private file contents or underlying paths in errors.
            raise HTTPException(422, "Document extraction failed; try a readable supported file.")

    @router.get("/documents/{ident}/passages")
    def passages(ident: str, offset: int = 0):
        return guarded(studio.document_passages, ident, offset)

    @router.post("/lessons")
    def teach(lesson: Lesson):
        return guarded(studio.teach, lesson)

    @router.post("/chat")
    def chat(query: Query):
        return studio.owner_query(query.question)

    @router.patch("/library/{kind}/{ident}")
    def decide(kind: str, ident: str, decision: Decision):
        return guarded(studio.decide, kind, ident, decision)

    @router.delete("/library/{kind}/{ident}")
    def delete(kind: str, ident: str):
        guarded(studio.delete, kind, ident)
        return {"status": "deleted"}

    from backend.app.services import website_learning
    website_learning.register(router, studio)
    app.include_router(router)
    return studio
