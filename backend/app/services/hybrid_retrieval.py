
import math
import logging
import re
import numpy as np

from collections import Counter
from uuid import UUID
from fastapi import HTTPException
from pydantic import BaseModel, Field


STOP_WORDS = set(
    "a an the of for in on to and or is are was were "
    "be been being who what where when why how explain "
    "tell show me my this that these those case document "
    "documents record records page pages please find give"
    .split()
)

ID_PATTERN = re.compile(
    r"\b[a-z]{1,12}-\d+[a-z]?\b",
    re.I
)


def tokenize(text):

    words = re.findall(
        r"[^\W_]+(?:[-/][^\W_]+)*",
        text.casefold()
    )

    return [
        word for word in words
        if word not in STOP_WORDS
    ]


def cosine(a, b):

    try:

        x = np.asarray(a, dtype=np.float64)
        y = np.asarray(b, dtype=np.float64)

        if (
            x.ndim != 1
            or y.ndim != 1
            or x.shape != y.shape
            or not x.size
            or not np.isfinite(x).all()
            or not np.isfinite(y).all()
        ):
            return None

        denominator = np.linalg.norm(x) * np.linalg.norm(y)

        if denominator <= 0:
            return None

        score = float(np.dot(x, y) / denominator)

        if not math.isfinite(score):
            return None

        return max(-1.0, min(1.0, score))

    except (ValueError, TypeError, OverflowError):

        return None


def rank_chunks(chunks, question, query_embedding, top_k=8):

    chunks = [
        chunk for chunk in chunks
        if isinstance(chunk, dict)
        and isinstance(chunk.get("text"), str)
        and chunk["text"].strip()
    ]

    if not chunks:
        return []

    query_terms = set(tokenize(question))

    query_ids = {
        item.casefold()
        for item in ID_PATTERN.findall(question)
    }

    counts = [
        Counter(tokenize(chunk["text"]))
        for chunk in chunks
    ]

    document_frequency = Counter(
        word
        for counter in counts
        for word in counter
    )

    lengths = [
        sum(counter.values())
        for counter in counts
    ]

    average_length = max(
        1.0,
        sum(lengths) / len(lengths)
    )

    total = len(chunks)

    lexical_scores = {}
    semantic_scores = {}
    exact_matches = {}

    for i, chunk in enumerate(chunks):

        counter = counts[i]
        score = 0.0

        for word in query_terms:

            frequency = counter[word]

            if not frequency:
                continue

            df = document_frequency[word]

            idf = math.log(
                1 + (total - df + 0.5) / (df + 0.5)
            )

            denominator = frequency + 1.5 * (
                0.25 + 0.75 * lengths[i] / average_length
            )

            score += (
                idf * frequency * 2.5 / denominator
            )

        if score > 0:
            lexical_scores[i] = score

        exact_matches[i] = sorted(
            query_ids.intersection(counter.keys())
        )

        if query_embedding is not None:

            similarity = cosine(
                query_embedding,
                chunk.get("embedding")
            )

            if similarity is not None and similarity > 0:
                semantic_scores[i] = similarity

    def ranks(scores):

        ordered = sorted(
            scores,
            key=lambda index: (-scores[index], index)
        )

        return {
            index: position
            for position, index in enumerate(ordered, 1)
        }

    lexical_rank = ranks(lexical_scores)
    semantic_rank = ranks(semantic_scores)

    if semantic_rank and lexical_rank:
        method = "hybrid_bm25_rrf"

    elif semantic_rank:
        method = "semantic_only"

    else:
        method = "bm25_only"

    candidates = []

    for i in set(lexical_rank) | set(semantic_rank):

        fused = 0.0

        if i in lexical_rank:
            fused += 1 / (30 + lexical_rank[i])

        if i in semantic_rank:
            fused += 1 / (30 + semantic_rank[i])

        # Give exact exhibit identifiers strong priority.
        fused += 0.10 * len(exact_matches[i])

        item = {
            key: value
            for key, value in chunks[i].items()
            if key != "embedding"
        }

        item.update({
            "similarity": semantic_scores.get(i, 0.0),
            "keyword_score": (
                len(query_terms.intersection(counts[i]))
                / max(1, len(query_terms))
            ),
            "bm25_score": lexical_scores.get(i, 0.0),
            "retrieval_score": fused,
            "exact_matches": exact_matches[i],
            "retrieval_method": method
        })

        candidates.append((fused, i, item))

    candidates.sort(
        key=lambda row: (-row[0], row[1])
    )

    selected = []
    deferred = []
    page_counts = Counter()

    limit = max(1, min(int(top_k), 50))

    for _, index, item in candidates:

        location = (
            item.get("source_reference")
            or item.get("page_number")
            or item.get("record_index")
            or index
        )

        key = (
            item.get("source_document_id")
            or item.get("filename"),
            str(location)
        )

        if page_counts[key] >= 2:
            deferred.append(item)
            continue

        page_counts[key] += 1
        selected.append(item)

        if len(selected) >= limit:
            break

    if len(selected) < limit:
        selected.extend(
            deferred[:limit - len(selected)]
        )

    return selected


def retrieve(document_id, question, top_k=8, semantic=True):

    from backend.app.services.rag_service import (
        get_document_data,
        generate_embedding
    )

    data = get_document_data(document_id)
    embedding = None

    if semantic:

        try:
            embedding = generate_embedding(question)

        except Exception as error:

            logging.getLogger(__name__).warning(
                "Embedding unavailable; using keyword search (%s)",
                type(error).__name__
            )

    return rank_chunks(
        data.get("chunks", []),
        question,
        embedding,
        top_k=top_k
    )


class EvidenceSearchRequest(BaseModel):

    question: str = Field(min_length=1, max_length=4000)
    top_k: int = Field(default=8, ge=1, le=20)
    semantic: bool = True


def register_evidence_search(app):

    @app.post("/cases/{case_id}/search-evidence")

    def search_evidence(
        case_id: UUID,
        request: EvidenceSearchRequest
    ):

        question = request.question.strip()

        if not question:
            raise HTTPException(400, "Question is required.")

        try:

            results = retrieve(
                str(case_id),
                question,
                top_k=request.top_k,
                semantic=request.semantic
            )

        except FileNotFoundError:

            raise HTTPException(404, "Case index not found.")

        return {
            "case_id": str(case_id),
            "question": question,
            "status": "retrieved" if results else "no_match",
            "total_results": len(results),
            "method": (
                results[0]["retrieval_method"]
                if results else "no_match"
            ),
            "results": results,
            "limitation": (
                "Retrieval scores indicate ranking, not factual "
                "accuracy, legal applicability or confidence."
            )
        }
