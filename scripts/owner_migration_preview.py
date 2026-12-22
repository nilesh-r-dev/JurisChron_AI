"""Read-only inventory for the JurisChron desktop-to-cloud owner migration.
Prints counts and file sizes, not case text, chat messages or credentials.
Run from the original Windows project root with Python 3.12.
"""
import argparse
import json
import os
import sqlite3
from collections import Counter
from pathlib import Path
from uuid import UUID

MIB = 1024 * 1024
MAX_UPLOAD = 10 * MIB
ALLOWED = {'.pdf', '.docx', '.txt'}


def db(path):
    if not path.is_file():
        raise FileNotFoundError(str(path))
    con = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA query_only=ON')
    return con


def table_names(con):
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')")}


def counts(path, tables):
    if not path.is_file():
        return {'status': 'missing'}
    con = db(path)
    try:
        names = table_names(con)
        return {name: con.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0]
                for name in tables if name in names}
    finally:
        con.close()


def file_size(path):
    return sum(p.stat().st_size for p in path.rglob('*') if p.is_file()) if path.is_dir() else (path.stat().st_size if path.is_file() else 0)


def canonical_id(value):
    try:
        return str(UUID(str(value))) if str(UUID(str(value))) == str(value) else None
    except (ValueError, TypeError, AttributeError):
        return None


def inspect(root, local):
    root, local = root.resolve(), local.resolve()
    problems = Counter()
    authdir = local / 'google_auth'
    # Read a single non-secret field; do not print or copy other auth configuration.
    owner = json.loads((authdir / 'config.json').read_text(encoding='utf-8-sig')).get('owner_email', '')
    owner = owner.strip().lower() if isinstance(owner, str) else ''
    if not owner or '@' not in owner:
        raise ValueError('Local owner email is missing')
    catalog = root / 'database' / 'jurischron.db'
    page_dir = root / 'backend' / 'vector_store' / 'page_records'
    upload_dir = root / 'backend' / 'uploads'
    if not page_dir.is_dir() or not upload_dir.is_dir():
        raise FileNotFoundError('Original page-record or upload directory missing')
    con = db(catalog)
    try:
        cases = {r['case_id']: dict(r) for r in con.execute('SELECT case_id FROM cases')}
        docs = {(r['case_id'], r['document_id']): r['filename'] for r in con.execute('SELECT case_id,document_id,filename FROM documents')}
        catalog_counts = {t: con.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in ('cases','documents','timeline_events')}
    finally:
        con.close()
    catalog_keys = set(cases)
    known_files = set()
    record_count = record_chars = 0
    text_by_document = Counter()
    page_counts = Counter()
    for file in sorted(page_dir.glob('*.json')):
        cid = canonical_id(file.stem)
        if not cid:
            problems['invalid_case_record_filename'] += 1
            continue
        try:
            records = json.loads(file.read_text(encoding='utf-8-sig'))
            if not isinstance(records,list) or not all(isinstance(x,dict) for x in records):
                raise ValueError()
        except (OSError,ValueError):
            problems['unreadable_case_records'] += 1
            continue
        cases.setdefault(cid, {})
        record_count += len(records)
        for r in records:
            did, name = r.get('source_document_id'), r.get('filename')
            if not canonical_id(did) or not isinstance(name,str) or not name:
                problems['invalid_document_reference'] += 1
                continue
            key = (cid,did)
            if key in docs and docs[key] != name:
                problems['conflicting_document_name'] += 1
                continue
            docs[key] = name
            lines = r.get('lines')
            if not isinstance(lines,list) or not all(isinstance(x,dict) and isinstance(x.get('text'),str) for x in lines):
                problems['invalid_record_lines'] += 1
                continue
            n = sum(len(x['text'])+1 for x in lines)
            record_chars += n
            text_by_document[key] += n
            page_counts[key] += 1
    total_bytes = 0
    available = 0
    for (cid,did), name in docs.items():
        if not canonical_id(cid) or not canonical_id(did) or not isinstance(name,str):
            problems['invalid_catalog_document'] += 1
            continue
        ext = Path(name).suffix.lower()
        path = upload_dir / (did + ext)
        if not path.is_file():
            problems['missing_original_file'] += 1
            continue
        known_files.add(path.resolve())
        size = path.stat().st_size
        total_bytes += size
        available += 1
        if ext not in ALLOWED:
            problems['unsupported_cloud_file_type'] += 1
        if not 0 < size <= MAX_UPLOAD:
            problems['file_over_cloud_limit_or_empty'] += 1
        if not text_by_document[(cid,did)]:
            problems['documents_without_saved_text'] += 1
        if text_by_document[(cid,did)] > 160000 or page_counts[(cid,did)] > 160:
            problems['documents_needing_larger_index'] += 1
    orphan_files = sum(p.resolve() not in known_files for p in upload_dir.iterdir() if p.is_file())
    chat_path = local / 'chat_sessions.db'
    con = db(chat_path)
    try:
        sessions = list(con.execute('SELECT id,case_id FROM chat_sessions'))
        chats = {
            'sessions': len(sessions),
            'turns': con.execute('SELECT count(*) FROM chat_turns').fetchone()[0],
            'longest_session_turns': con.execute('SELECT coalesce(max(n),0) FROM (SELECT count(*) n FROM chat_turns GROUP BY session_id)').fetchone()[0],
            'response_json_bytes': con.execute('SELECT coalesce(sum(length(CAST(response_json AS BLOB))),0) FROM chat_turns').fetchone()[0],
            'sessions_with_missing_case': sum(bool(s['case_id']) and s['case_id'] not in cases for s in sessions),
            'turns_without_session': con.execute('SELECT count(*) FROM chat_turns t LEFT JOIN chat_sessions s ON t.session_id=s.id WHERE s.id IS NULL').fetchone()[0],
        }
        if 'chat_session_titles' in table_names(con):
            chats['custom_titles'] = con.execute('SELECT count(*) FROM chat_session_titles').fetchone()[0]
        invalid = 0
        for row in con.execute('SELECT response_json FROM chat_turns'):
            try:
                if not isinstance(json.loads(row[0]),dict):
                    invalid += 1
            except (ValueError, TypeError):
                invalid += 1
        chats['unreadable_responses'] = invalid
    finally:
        con.close()
    learning = counts(local / 'learning_studio.db', ('ls_documents','ls_lessons','ls_passages','ls_web_sources'))
    law = root / 'legal_library' / 'law_index.db'
    judgment = root / 'judgment_library' / 'judgments.db'
    # Some installations have the libraries under backend; prefer the actual existing indexes.
    if not law.is_file(): law = root / 'backend' / 'legal_library' / 'law_index.db'
    if not judgment.is_file(): judgment = root / 'backend' / 'judgment_library' / 'judgments.db'
    learning['database_mib'] = round(file_size(local/'learning_studio.db')/MIB,2)
    return {
        'owner_email': owner,
        'case_catalog': catalog_counts,
        'cases_including_saved_page_records': len(cases),
        'case_records_not_in_catalog': len(set(cases)-catalog_keys),
        'document_references': len(docs),
        'original_files_found': available,
        'original_files_mib': round(total_bytes/MIB,2),
        'existing_record_count': record_count,
        'existing_record_text_characters': record_chars,
        'unlinked_upload_files': orphan_files,
        'checks': dict(problems),
        'chat_history': chats,
        'learning_studio': learning,
        'law_index_mib': round(file_size(law)/MIB,2),
        'judgment_index_mib': round(file_size(judgment)/MIB,2),
        'legal_library_total_mib': round(file_size(root/'legal_library')/MIB,2),
        'judgment_library_total_mib': round(file_size(root/'judgment_library')/MIB,2),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path.cwd())
    parser.add_argument('--local-data', type=Path, default=Path(os.environ.get('LOCALAPPDATA',str(Path.home()))) / 'JurisChron_AI')
    args = parser.parse_args()
    try:
        info = inspect(args.root,args.local_data)
    except (OSError, ValueError, sqlite3.Error) as exc:
        # Type only avoids exposing SQL values, credentials, case content or path details.
        print('PREVIEW STOPPED: '+type(exc).__name__+'. No changes made.')
        raise SystemExit(1)
    print('JURISCHRON OWNER MIGRATION PREVIEW - READ ONLY')
    print(json.dumps(info,indent=2,ensure_ascii=True))
    print('No files, cloud accounts or databases changed. Nothing uploaded.')


if __name__ == '__main__':
    main()
