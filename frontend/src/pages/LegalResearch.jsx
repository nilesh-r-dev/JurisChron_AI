import { useState } from "react";
import Markdown from "../components/WorkspaceMarkdown";
import remarkGfm from "remark-gfm";

import SourceCitation from "../components/SourceCitation";
import { useWorkspaceApi, useMemberWorkspace } from "../hooks/useWorkspaceApi";

function safeLink(value) {

  try {

    const url = new URL(value);

    return ["https:", "http:"].includes(url.protocol)
      ? url.href
      : "";

  } catch {
    return "";
  }

}

export default function LegalResearch() {
  const api=useWorkspaceApi(), member=useMemberWorkspace();

  const [mode, setMode] = useState("law");
  const [question, setQuestion] = useState("");
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function search(event) {

    event.preventDefault();

    if (busy || !question.trim()) return;

    setBusy(true);
    setError("");
    setResult(null);

    try {

      const response = mode === "judgments"

        ? await api("/judgments/search", "POST", {
            query: question.trim(),
            limit: 5
          })

        : await api(
            mode === "explain" ? "/legal-explain" : "/legal-ask",
            "POST",
            { question: question.trim() }
          );

      setResult(response);

    } catch (error) {

      setError(error.message);

    } finally {

      setBusy(false);

    }

  }

  return (
    <section className="page">

      <h1>Legal Research</h1>

      <p>
        Research Indian statutes and judgments from the local library.
        Verify amendments, dates and applicability.
      </p>

      <form className="research-card" onSubmit={search}>

        <div className="research-controls">

          <select
            aria-label="Research type"
            value={mode}
            disabled={busy}
            onChange={event => {
              setMode(event.target.value);
              setResult(null);
            }}
          >

            <option value="law">{member?"Search uploaded sources":"Statutory sources"}</option>

            <option value="explain">AI legal explanation</option>

            <option value="judgments">{member?"Search case documents":"Similar judgments"}</option>

          </select>

        </div>

        <textarea
          aria-label="Research question"
          placeholder="Example: Constitution Article 21"
          value={question}
          disabled={busy}
          onChange={event => setQuestion(event.target.value)}
        />

        <button
          className="primary"
          disabled={busy || !question.trim()}
        >
          {busy ? "Researching..." : "Research"}
        </button>

      </form>

      {error && <p className="error">{error}</p>}

      {result && (

        <div className="dashboard-panel">

          <small>Status: {result.status || "Response received"}</small>

          {result.answer && (
            <div className="markdown">
              <Markdown remarkPlugins={[remarkGfm]}>
                {result.answer}
              </Markdown>
            </div>
          )}

          <SourceCitation sources={result.sources || []} />

          {typeof result.source_answer === "string" &&
            result.source_answer !== result.answer && (

              <details>

                <summary>Original research answer</summary>

                <div className="markdown">

                  <Markdown remarkPlugins={[remarkGfm]}>
                    {result.source_answer}
                  </Markdown>

                </div>

              </details>

          )}

          {Array.isArray(result.results) && !result.results.length && (
            <p>No matching judgments found in the local collection.</p>
          )}

          {(result.results || []).map((judgment, index) => (

            <article
              className="source"
              key={judgment.judgment_id || index}
            >

              <h3>{judgment.title || "Judgment"}</h3>

              {safeLink(judgment.source_url) && (

                <a
                  href={safeLink(judgment.source_url)}
                  target="_blank"
                  rel="noreferrer"
                >
                  Original judgment
                </a>

              )}

              {(judgment.matches || []).map((match, position) => (

                <div key={position}>

                  <p>PDF page {match.pdf_page}</p>

                  <blockquote>{match.excerpt}</blockquote>

                  {safeLink(match.source_url) && (

                    <a
                      href={safeLink(match.source_url)}
                      target="_blank"
                      rel="noreferrer"
                    >
                      Source page
                    </a>

                  )}

                </div>

              ))}

            </article>

          ))}

        </div>

      )}

    </section>
  );
}
