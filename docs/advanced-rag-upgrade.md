# JurisChron: advanced retrieval release candidate

This upgrade preserves the original owner/session authorization, publication
filters, exact statutory lookup, repeal/commencement logic, and bounded
public-only Qwen controller. It does not deploy new services or alter Supabase.

## What is implemented

- Public candidate ranking combines existing PostgreSQL full-text retrieval with
  candidate-set BM25, sentence-level proximity, curated multilingual legal
  concept vectors and source diversity. This is **not** a neural embedding
  database or a cross-encoder. A single equivalent phrase retry is allowed
  only after an empty broad search; exact references never broaden.
- Private case ranking adds request-local BM25, with the prior date/person
  gates, evidence inventory and owner checks unchanged. No outside-model call.
- Scanned PDF OCR uses local PDFium rasterization and the existing
  English/Hindi/Marathi Tesseract worker. Only pages lacking extractable text
  are OCR candidates: at most three per file, bounded raster dimensions,
  existing input limits and subprocess isolation. The original and page
  citations are preserved. Mixed PDFs with unprocessed blank pages are
  partial; OCR can be inaccurate and must be checked. This is not full image
  reasoning. Existing already-indexed partial files are not auto-reindexed.
- Evaluation script computes precision@k, recall@k, MRR@k, nDCG@k and mean
  retrieval time from explicit labels. It compares BM25 and hybrid ranking.
- A local public-source graph exporter records explicit provision mentions
  and evidence, not inferred legal applicability. No graph DB or private
  data export is added. The caller is responsible for providing an approved
  public export; the script also filters unsupported source kinds/URLs.

## Run the benchmark

From repo root:

    python -m scripts.jurischron_rag_benchmark
    python -m scripts.jurischron_rag_benchmark --dataset labelled_public.json --k 5

Dataset schema: an object containing passages (each id/text) and queries
(each question/relevant list of passage ids). The bundled synthetic fixture has
8 queries and 10 passages. It validates plumbing rather than measuring Indian
legal accuracy or proving a gain over BM25. Use a held-out, expert-labelled
corpus with hard negatives and differently worded, multilingual questions.

## Optional offline neural experiment

Install sentence-transformers in a **separate local research environment**;
supply vetted, already-downloaded embedding and cross-encoder directories.

    python -m scripts.jurischron_rag_benchmark --dataset labelled_public.json --embedding-model /path/to/local-embedding --reranker-model /path/to/local-reranker

The experiment forces offline model loading and disables remote model code.
It runs on CPU, and is not part of the hosted dependency list. The optional
neural experiment has not been run here (no model weights provisioned).
Candidate ranking and private processing remain available without these models.

## Graph export

    python -m scripts.jurischron_public_graph approved_public_passages.json graph.json

Input rows must use source_kind, source_url, source_id, chunk_no, filename,
source_reference and content as returned by approved public retrieval. Do not
use an authenticated private case or learning export. Output is JSON nodes /
edges, evidence and source references. It is suitable for inspecting a small
graph before adopting Neo4j; it is not a deployed graph retrieval system.

## Further phases, not silently activated

- Dense multilingual embedding search: evaluate BGE-M3 or a smaller vetted
  model on held-out questions; select a compatible dimension and version;
  then make a migration-reviewed, public-only pgvector index. Do not embed
  private records via a hosted API. Use versioned source identities and delete
  embeddings when their sources are withdrawn. Heavy model loading must not
  be inserted into the free Render process without capacity/latency testing.
- Specialized multi-agent orchestration: current bounded public research
  planner and private evidence specialists remain; evaluate additional
  decompositions and validation independently before introducing LangGraph
  or increasing Groq calls. Use an action/token/time budget.
- Semantic caching: don't cache private questions or globally return stored
  legal answers. A future public-only cache must include source publication
  revision and model/version, expire on source changes, and preserve citations.
  Existing request-local reuse and saved-answer rules remain unchanged.
- Graph database, Docling/table intelligence, RAGAS/MLflow and LoRA/QLoRA:
  require suitable dependency capacity, a labelled/licensed dataset and
  explicit evaluation. No synthetic fine-tuning numbers or training claims.
  Do not train on private files or automatically learn from user feedback.
- A model cannot guarantee correctness or winning a case. Continue review of
  official source versions.

## Deployment checks

Review and test on the upgrade branch before merging; the only hosted new
dependency is the pinned PDFium wheel. Confirm Render build memory and
CPU, public retrieval, existing owner/session isolation, scanned PDF indexing
and cold-start behaviour using synthetic data; deploy no secrets and no
database changes. Roll back if cloud OCR is too resource-intensive.

## Retrieval resilience

- A public search runs in a transaction savepoint with a 4.5-second per-statement
  timeout. A cancelled statement rolls back the savepoint, not the user's chat.
- Independent topics are deduplicated per request; later topics are not started
  once the 9-second retrieval budget has elapsed. Partial results are identified
  as incomplete; a timeout is never reported as an absent legal rule.
- Broad fallback searches rank indexed passage keys first and materialize full
  text and citation metadata only for the top 240 candidates. Existing approval
  filters apply before ranking and again during projection.
- The readiness endpoint reports release rag-resilience-v1. No new database
  grants, data migrations, remote private inference or credentials are required.
- 224 cloud unit tests passed; the new broad SQL was checked using PostgreSQL
  EXPLAIN against the existing public index. End-to-end authenticated chat and
  hosted performance still require verification after deployment.
