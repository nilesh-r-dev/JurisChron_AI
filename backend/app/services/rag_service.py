
import json
import re
import numpy as np

from pathlib import Path
from backend.app.services.ollama_service import generate_embedding


# --------------------------------------------------
# STORAGE CONFIGURATION
# --------------------------------------------------

BASE_DIR = Path(__file__).resolve().parents[2]
VECTOR_STORE_DIR = BASE_DIR / "vector_store"
VECTOR_STORE_DIR.mkdir(parents=True, exist_ok=True)


# --------------------------------------------------
# TEXT CHUNKING
# --------------------------------------------------

def split_text_into_chunks(text, chunk_size=1000, overlap=150):

    if chunk_size <= 0 or overlap < 0 or overlap >= chunk_size:
        raise ValueError("Invalid chunk size or overlap.")

    text = text.strip()

    if not text:
        return []

    chunks = []
    start = 0
    chunk_index = 0

    while start < len(text):

        end = min(start + chunk_size, len(text))

        if end < len(text):
            boundary = text.rfind("\n", start + chunk_size // 2, end)

            if boundary == -1:
                boundary = text.rfind(" ", start + chunk_size // 2, end)

            if boundary > start:
                end = boundary

        chunk_text = text[start:end].strip()

        if chunk_text:
            chunks.append({
                "chunk_index": chunk_index,
                "start_char": start,
                "end_char": end,
                "text": chunk_text
            })
            chunk_index += 1

        if end >= len(text):
            break

        start = max(end - overlap, start + 1)

    return chunks


# --------------------------------------------------
# SOURCE DOCUMENT EXTRACTION
# --------------------------------------------------

def extract_source_documents(text):

    pattern = re.compile(
        r"(?ms)^\s*SOURCE DOCUMENT:\s*(.*?)\s*\n"
        r"\s*DOCUMENT ID:\s*(.*?)\s*\n"
        r"(.*?)(?=^\s*SOURCE DOCUMENT:|\Z)"
    )

    matches = list(pattern.finditer(text))
    source_documents = []

    for match in matches:

        filename = match.group(1).strip()
        source_document_id = match.group(2).strip()
        document_text = match.group(3).strip()

        if document_text:
            source_documents.append({
                "filename": filename,
                "source_document_id": source_document_id,
                "text": document_text
            })

    if not source_documents:
        source_documents.append({
            "filename": None,
            "source_document_id": None,
            "text": text.strip()
        })

    return source_documents


# --------------------------------------------------
# SOURCE REFERENCES
# --------------------------------------------------

def build_source_reference(record):

    page = record.get("page_number")
    paragraph = record.get("paragraph_number")
    table = record.get("table_number")
    row = record.get("row_number")

    if table is not None and row is not None:
        return f"Table {table}, row {row}"

    if table is not None:
        return f"Table {table}"

    if paragraph is not None:
        return f"Paragraph {paragraph}"

    if page is not None:
        return f"Page {page}"

    return "Source location unavailable"


# --------------------------------------------------
# BUILD CHUNKS FROM SOURCE RECORDS
# --------------------------------------------------

def build_chunks_from_page_records(
    page_records,
    chunk_size=1000,
    overlap=150
):

    stored_chunks = []
    global_chunk_index = 0

    for record_index, record in enumerate(page_records):

        lines = record.get("lines", [])

        record_text = "\n".join(
            str(line.get("text", "")).strip()
            for line in lines
            if line.get("text")
        ).strip()

        if not record_text:
            record_text = str(record.get("text", "")).strip()

        if not record_text:
            continue

        metadata = {
            "filename": record.get("filename"),
            "source_document_id": record.get("source_document_id"),
            "page_number": record.get("page_number"),
            "paragraph_number": record.get("paragraph_number"),
            "table_number": record.get("table_number"),
            "row_number": record.get("row_number"),
            "record_index": record_index,
        }

        source_reference = build_source_reference(record)

        for chunk in split_text_into_chunks(
            record_text,
            chunk_size=chunk_size,
            overlap=overlap
        ):

            stored_chunks.append({
                "chunk_index": global_chunk_index,
                "start_char": chunk["start_char"],
                "end_char": chunk["end_char"],
                "text": chunk["text"],
                **metadata,
                "source_reference": source_reference,
            })

            global_chunk_index += 1

    return stored_chunks


# --------------------------------------------------
# STORAGE PATH
# --------------------------------------------------

def get_document_path(document_id):

    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "_", document_id)

    return VECTOR_STORE_DIR / f"{safe_id}.json"


# --------------------------------------------------
# ADD DOCUMENT
# --------------------------------------------------

def add_document(document_id, text, page_records=None):

    if not text or not text.strip():
        raise ValueError("Document contains no text.")

    source_documents = extract_source_documents(text)

    if page_records:
        stored_chunks = build_chunks_from_page_records(page_records)

    else:
        stored_chunks = []
        global_chunk_index = 0

        for source in source_documents:

            for chunk in split_text_into_chunks(source["text"]):

                stored_chunks.append({
                    "chunk_index": global_chunk_index,
                    "start_char": chunk["start_char"],
                    "end_char": chunk["end_char"],
                    "text": chunk["text"],
                    "filename": source["filename"],
                    "source_document_id": (
                        source["source_document_id"] or document_id
                    ),
                    "page_number": None,
                    "paragraph_number": None,
                    "table_number": None,
                    "row_number": None,
                    "record_index": None,
                    "source_reference": "Source location unavailable",
                })

                global_chunk_index += 1

    if not stored_chunks:
        raise ValueError("No document chunks were generated.")

    print(f"Generating embeddings for {len(stored_chunks)} chunks...")

    for index, chunk in enumerate(stored_chunks):

        embedding = generate_embedding(chunk["text"])

        if not embedding:
            raise ValueError(
                f"Embedding generation failed for chunk {index}."
            )

        chunk["embedding"] = embedding

        if (index + 1) % 50 == 0:
            print(f"Embedded {index + 1}/{len(stored_chunks)} chunks")

    document_data = {
        "index_version": 2,
        "document_id": document_id,
        "total_documents": len(source_documents),
        "total_chunks": len(stored_chunks),
        "full_text": text,
        "page_records": page_records or [],
        "chunks": stored_chunks,
    }

    storage_path = get_document_path(document_id)

    temporary_path = storage_path.with_name(
        storage_path.stem + ".tmp" + storage_path.suffix
    )

    try:

        with open(temporary_path, "w", encoding="utf-8") as file:
            json.dump(document_data, file, ensure_ascii=False)

        temporary_path.replace(storage_path)

    except Exception:

        if temporary_path.exists():
            temporary_path.unlink()

        raise

    return {
        "document_id": document_id,
        "total_documents": len(source_documents),
        "total_chunks": len(stored_chunks),
        "total_source_records": len(page_records or []),
        "message": "Documents indexed with source references successfully."
    }


# --------------------------------------------------
# READ COMPLETE DOCUMENT
# --------------------------------------------------

def get_document_data(document_id):

    storage_path = get_document_path(document_id)

    if not storage_path.exists():
        raise FileNotFoundError("Document vectors not found.")

    with open(storage_path, "r", encoding="utf-8") as file:
        return json.load(file)


def get_document_page_records(document_id):

    document_data = get_document_data(document_id)

    return document_data.get("page_records", [])


# --------------------------------------------------
# EXTRACT EVIDENCE INVENTORY
# --------------------------------------------------

def extract_evidence_inventory(document_id):

    page_records = get_document_page_records(document_id)

    if not page_records:
        raise ValueError(
            "Page records are not available. Please re-upload the document."
        )

    heading_pattern = re.compile(
        r"^\s*Document\s+([A-N])\s*[-–—:]\s*(.*?)\s*$",
        re.IGNORECASE
    )

    stop_pattern = re.compile(
        r"^\s*(?:\d+\.\s+)?"
        r"(?:PETITIONER'S CLAIMS|RESPONDENT'S ARGUMENTS|"
        r"DISPUTED ISSUES|INFORMATION NOT AVAILABLE|"
        r"COURT PROCEEDINGS|FINAL CASE STATUS|"
        r"INSTRUCTIONS FOR AI ANALYSIS)\b",
        re.IGNORECASE
    )

    entries = []
    current = None

    def save_current():

        if not current:
            return

        lines = current["lines"]

        raw_text = "\n".join(
            item["text"] for item in lines
        ).strip()

        if not raw_text:
            return

        def find_field(pattern):

            for item in lines:
                match = re.search(
                    pattern,
                    item["text"],
                    re.IGNORECASE
                )
                if match:
                    return match.group(1).strip()

            return None

        entries.append({
            "label": current["label"],
            "name": current["name"],
            "date": find_field(r"^\s*Date(?:s)?\s*:\s*(.+)$"),
            "reference": find_field(r"^\s*Reference\s*:\s*(.+)$"),
            "purpose": find_field(
                r"^\s*Intended to support\s*:\s*(.*)$"
            ),
            "attachment_status": find_field(
                r"^\s*Status\s*:\s*(.+)$"
            ),
            "source_filename": current["filename"],
            "source_document_id": current["source_document_id"],
            "source_page": current["start_page"],
            "source_line": current["start_line"],
            "source_end_page": lines[-1].get("page_number"),
            "source_end_line": lines[-1].get("line_number"),
            "source_paragraph": current["start_paragraph"],
            "raw_text": raw_text
        })

    for page in page_records:

        for line in page.get("lines", []):

            text = line.get("text", "").strip()

            if not text:
                continue

            match = heading_pattern.match(text)

            if match:

                save_current()

                current = {
                    "label": f"Document {match.group(1).upper()}",
                    "name": match.group(2).strip(),
                    "filename": page.get("filename"),
                    "source_document_id": page.get("source_document_id"),
                    "start_page": page.get("page_number"),
                    "start_line": line.get("line_number"),
                    "start_paragraph": line.get("paragraph_number"),
                    "lines": [line]
                }

                continue

            if current:

                if stop_pattern.match(text):
                    save_current()
                    current = None
                    continue

                if (
                    page.get("filename") != current["filename"]
                    or page.get("source_document_id")
                    != current["source_document_id"]
                ):
                    save_current()
                    current = None
                    continue

                current["lines"].append({
                    **line,
                    "page_number": page.get("page_number")
                })

    save_current()

    seen_labels = {}
    seen_content = {}

    for entry in entries:

        label = entry["label"]

        entry["duplicate_label"] = label in seen_labels
        seen_labels[label] = True

        normalized = re.sub(
            r"\s+",
            " ",
            entry["raw_text"].lower()
        ).strip()

        entry["exact_duplicate_of"] = seen_content.get(normalized)

        if normalized not in seen_content:
            seen_content[normalized] = label

    return {
        "total_entries": len(entries),
        "entries": entries,
        "message": "Inventory extracted from the complete stored document."
    }


# --------------------------------------------------
# COSINE SIMILARITY
# --------------------------------------------------

def calculate_similarity(query_embedding, chunk_embedding):

    query_vector = np.array(query_embedding, dtype=np.float32)
    chunk_vector = np.array(chunk_embedding, dtype=np.float32)

    denominator = (
        np.linalg.norm(query_vector)
        * np.linalg.norm(chunk_vector)
    )

    if denominator == 0:
        return 0.0

    similarity = np.dot(query_vector, chunk_vector) / denominator

    return float(similarity)


# --------------------------------------------------
# HYBRID RETRIEVAL
# --------------------------------------------------

def retrieve_relevant_chunks(document_id, question, top_k=4):

    document_data = get_document_data(document_id)
    chunks = document_data.get("chunks", [])

    if not chunks:
        return []

    query_embedding = generate_embedding(question)

    if not query_embedding:
        raise ValueError("Could not generate question embedding.")

    query_terms = set(
        re.findall(r"\b[a-zA-Z0-9]+\b", question.lower())
    )

    results = []

    for chunk in chunks:

        embedding = chunk.get("embedding")

        if not embedding:
            continue

        similarity = calculate_similarity(
            query_embedding,
            embedding
        )

        chunk_terms = set(
            re.findall(
                r"\b[a-zA-Z0-9]+\b",
                chunk.get("text", "").lower()
            )
        )

        keyword_score = (
            len(query_terms.intersection(chunk_terms))
            / len(query_terms)
            if query_terms else 0.0
        )

        retrieval_score = (
            0.75 * similarity + 0.25 * keyword_score
        )

        results.append({
            "chunk_index": chunk.get("chunk_index"),
            "start_char": chunk.get("start_char"),
            "end_char": chunk.get("end_char"),
            "text": chunk.get("text"),
            "filename": chunk.get("filename"),
            "source_document_id": chunk.get("source_document_id"),
            "source_reference": chunk.get("source_reference"),
            "page_number": chunk.get("page_number"),
            "paragraph_number": chunk.get("paragraph_number"),
            "table_number": chunk.get("table_number"),
            "row_number": chunk.get("row_number"),
            "record_index": chunk.get("record_index"),
            "similarity": similarity,
            "keyword_score": keyword_score,
            "retrieval_score": retrieval_score,
        })

    results.sort(
        key=lambda item: item["retrieval_score"],
        reverse=True
    )

    return results[:max(1, top_k)]

# Preserve the original retriever for evaluation.
retrieve_relevant_chunks_legacy = retrieve_relevant_chunks

def retrieve_relevant_chunks(document_id, question, top_k=4):

    from backend.app.services.hybrid_retrieval import retrieve

    return retrieve(
        document_id,
        question,
        top_k=top_k,
        semantic=True
    )
