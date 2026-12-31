# JurisChron's bounded Agentic RAG workflow

JurisChron uses hybrid, bounded agentic retrieval. It does not give a hosted
model autonomous database or network access.

## Public general legal chat

1. Resolve the conversation focus and decompose independent questions (up to
   four). Use exact statute identity, article/section and approved judgment
   retrieval before general lexical ranking.
2. Observe the retrieved public evidence. For a complex or weakly covered
   broad legal topic, construct a small menu of legal-library search actions.
   Exact, ambiguous, and named judgment/provision requests do not loosen the
   original identities.
3. Groq Qwen selects zero, one or two menu IDs in a bounded JSON planning call.
   The server validates the IDs, not model-provided query strings. It revalidates
   session ownership and runs only read-only approved public searches.
4. Merge novel relevant official sources (eight-source maximum), then generate
   the final explanation. Unsupported general education is separately labelled.
5. Check citations, answer formatting, provision coverage and known legal
   status. A fast answer that fails citation/grounding checks can get one
   bounded repair; failure returns an honest retrieval fallback.

Simple, adequately covered questions retain a single generation request.
Extra research is performed after reserving the chat turn to avoid blocking
the initial submission. The planner is optional; failure preserves initial
retrieval, and no unbounded model or tool loop is possible.

## Private case chat

Selected cases retain owner-scoped private retrieval, with deterministic
planning, independent topic retrieval, limited synonym retries, and existing
specialized timeline, case summary, legal-reference and evidence-review tools.
The backend processes private material without sending it to Groq. Explicit
private Learning Studio requests remain private. No additional public
permissions, schema changes, document exports or model training are needed.

The checks are not independent legal fact verification and do not certify an
answer, guarantee an outcome, or make a dated source current. Review official
sources for consequential decisions. The agent does not submit filings, browse
arbitrary websites or act on instructions embedded in documents.
