
import json
import logging
import sqlite3

from contextlib import contextmanager, asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, HTTPException

from backend.app.services.source_reliability import (
    attach_references,
    identity,
    event_description
)

def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def valid_id(value):
    try:
        return str(UUID(value)) == value
    except (ValueError, TypeError, AttributeError):
        return False

def dump(value):
    return json.dumps(value, ensure_ascii=False)

class CaseCatalog:

    def __init__(self, db_path, page_dir, timeline_dir, vector_dir):
        self.db_path = Path(db_path)
        self.page_dir = Path(page_dir)
        self.timeline_dir = Path(timeline_dir)
        self.vector_dir = Path(vector_dir)

    @contextmanager
    def connection(self):
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        con = sqlite3.connect(self.db_path, timeout=30)
        con.row_factory = sqlite3.Row

        try:
            con.execute("PRAGMA foreign_keys = ON")
            con.execute("PRAGMA busy_timeout = 30000")

            with con:
                yield con

        finally:
            con.close()

    def initialize(self):
        with self.connection() as con:

            con.executescript("""
            CREATE TABLE IF NOT EXISTS cases (
                case_id TEXT PRIMARY KEY,
                identity_json TEXT NOT NULL,
                first_imported_at TEXT NOT NULL,
                last_synced_at TEXT NOT NULL,
                page_count INTEGER NOT NULL,
                event_count INTEGER NOT NULL,
                timeline_available INTEGER NOT NULL,
                source_signature TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS documents (
                case_id TEXT NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
                document_key TEXT NOT NULL,
                document_id TEXT,
                filename TEXT NOT NULL,
                file_type TEXT,
                page_count INTEGER NOT NULL,
                PRIMARY KEY(case_id, document_key)
            );

            CREATE TABLE IF NOT EXISTS timeline_events (
                case_id TEXT NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
                event_index INTEGER NOT NULL,
                date TEXT,
                date_iso TEXT,
                event TEXT NOT NULL,
                source_document TEXT,
                document_id TEXT,
                source_reference_json TEXT,
                source_text TEXT,
                PRIMARY KEY(case_id, event_index)
            );

            CREATE INDEX IF NOT EXISTS timeline_date_idx
                ON timeline_events(case_id, date_iso);
            """)

    def signature(self, path):
        if not path.is_file():
            return None

        st = path.stat()

        return [st.st_mtime_ns, st.st_size]

    def sync_case(self, case_id):

        if not valid_id(case_id):
            raise ValueError("Invalid case ID.")

        pages = self.page_dir / (case_id + ".json")
        timeline = self.timeline_dir / (case_id + ".json")

        if not pages.is_file():
            raise FileNotFoundError("Case page records not found.")

        sig = dump([
            self.signature(pages),
            self.signature(timeline)
        ])

        with self.connection() as con:
            existing = con.execute(
                "SELECT source_signature FROM cases WHERE case_id = ?",
                (case_id,)
            ).fetchone()

            if existing and existing["source_signature"] == sig:
                return False

        records = json.loads(
            pages.read_text(encoding="utf-8-sig")
        )

        events = (
            json.loads(timeline.read_text(encoding="utf-8-sig"))
            if timeline.is_file()
            else []
        )

        if not isinstance(records, list) or not isinstance(events, list):
            raise ValueError("Unexpected case record format.")

        if not all(isinstance(x, dict) for x in records + events):
            raise ValueError("Invalid source record.")

        events = attach_references(events, records)
        ident = identity(records)

        docs = {}

        for r in records:
            doc_id = r.get("source_document_id")
            name = r.get("filename") or "Unknown file"
            key = doc_id or "filename:" + name

            if key not in docs:
                docs[key] = [
                    doc_id,
                    name,
                    r.get("file_type"),
                    0
                ]

            docs[key][3] += 1

        if sig != dump([
            self.signature(pages),
            self.signature(timeline)
        ]):
            raise RuntimeError(
                "Source files changed during synchronization; retry."
            )

        now = utc_now()

        with self.connection() as con:

            con.execute("""
                INSERT INTO cases VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(case_id) DO UPDATE SET
                    identity_json=excluded.identity_json,
                    last_synced_at=excluded.last_synced_at,
                    page_count=excluded.page_count,
                    event_count=excluded.event_count,
                    timeline_available=excluded.timeline_available,
                    source_signature=excluded.source_signature
            """, (
                case_id,
                dump(ident),
                now,
                now,
                len(records),
                len(events),
                int(timeline.is_file()),
                sig
            ))

            con.execute(
                "DELETE FROM documents WHERE case_id=?",
                (case_id,)
            )

            con.execute(
                "DELETE FROM timeline_events WHERE case_id=?",
                (case_id,)
            )

            con.executemany(
                "INSERT INTO documents VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (case_id, key, *values)
                    for key, values in docs.items()
                ]
            )

            con.executemany(
                "INSERT INTO timeline_events VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        case_id,
                        i,
                        e.get("date"),
                        e.get("date_iso"),
                        event_description(e),
                        e.get("source_document"),
                        e.get("document_id"),
                        dump(e.get("source_reference")),
                        e.get("source_text")
                    )
                    for i, e in enumerate(events, 1)
                ]
            )

        return True

    def refresh(self):
        self.initialize()

        updated = 0
        errors = []

        for path in sorted(self.page_dir.glob("*.json")):

            if not valid_id(path.stem):
                continue

            try:
                updated += int(self.sync_case(path.stem))

            except Exception as error:
                errors.append({
                    "case_id": path.stem,
                    "error": str(error)
                })

                logging.getLogger(__name__).warning(
                    "Case catalog sync failed for %s: %s",
                    path.stem,
                    error
                )

        return {
            "updated": updated,
            "sync_errors": errors
        }

    def public_case(self, row):
        item = dict(row)

        ident = json.loads(item.pop("identity_json"))
        item.pop("source_signature")

        item["identity"] = ident

        for key in ("case_number", "petitioner", "respondent"):
            values = list(ident.get(key, {}))
            item[key] = values[0] if len(values) == 1 else None

        item["timeline_available"] = bool(
            item["timeline_available"]
        )

        item["source_records_available"] = (
            self.page_dir / (item["case_id"] + ".json")
        ).is_file()

        item["vector_index_file_exists"] = (
            self.vector_dir / (item["case_id"] + ".json")
        ).is_file()

        return item

    def list_cases(self):

        with self.connection() as con:

            rows = con.execute("""
                SELECT cases.*, (
                    SELECT COUNT(*) FROM documents d
                    WHERE d.case_id=cases.case_id
                ) AS document_count
                FROM cases
                ORDER BY first_imported_at DESC, case_id
            """).fetchall()

        return [self.public_case(r) for r in rows]

    def detail(self, case_id):

        with self.connection() as con:

            row = con.execute(
                "SELECT * FROM cases WHERE case_id=?",
                (case_id,)
            ).fetchone()

            if row is None:
                raise FileNotFoundError("Case not in catalog.")

            docs = con.execute("""
                SELECT document_id, filename, file_type, page_count
                FROM documents
                WHERE case_id=?
                ORDER BY filename, document_key
            """, (case_id,)).fetchall()

            events = con.execute("""
                SELECT date, date_iso, event, source_document,
                       document_id, source_reference_json, source_text
                FROM timeline_events
                WHERE case_id=?
                ORDER BY event_index
            """, (case_id,)).fetchall()

        data = self.public_case(row)

        data["documents"] = [dict(x) for x in docs]
        data["timeline"] = []

        for r in events:
            e = dict(r)

            e["source_reference"] = json.loads(
                e.pop("source_reference_json")
            )

            data["timeline"].append(e)

        return data

def register_case_database(app, catalog):

    router = APIRouter(tags=["Case Management"])

    def startup_catalog():
        result = catalog.refresh()

        logging.getLogger(__name__).info(
            "SQLite catalog initialized; %s cases updated.",
            result["updated"]
        )

    previous_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def catalog_lifespan(application):
        async with previous_lifespan(application) as state:
            startup_catalog()
            yield state

    app.router.lifespan_context = catalog_lifespan

    @router.get("/database/health")
    def database_health():

        result = catalog.refresh()

        with catalog.connection() as con:
            counts = {
                table: con.execute(
                    f"SELECT COUNT(*) FROM {table}"
                ).fetchone()[0]
                for table in (
                    "cases",
                    "documents",
                    "timeline_events"
                )
            }

            integrity = con.execute(
                "PRAGMA quick_check"
            ).fetchone()[0]

        return {
            "database": "SQLite",
            "integrity": integrity,
            "status": (
                "ok"
                if integrity == "ok" and not result["sync_errors"]
                else "attention"
            ),
            "counts": counts,
            **result
        }

    @router.get("/cases")
    def list_case_api():

        result = catalog.refresh()
        cases = catalog.list_cases()

        return {
            "total_cases": len(cases),
            "cases": cases,
            **result
        }

    @router.get("/cases/{case_id}")
    def case_detail_api(case_id: str):

        if not valid_id(case_id):
            raise HTTPException(
                status_code=400,
                detail="Invalid case ID."
            )

        try:
            catalog.sync_case(case_id)

            return catalog.detail(case_id)

        except FileNotFoundError:
            raise HTTPException(
                status_code=404,
                detail="Case not found."
            )

    app.include_router(router)
