import { t, uiMessage, useLanguage } from "../i18n/language.jsx";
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

export default function LegalResearch({ui}) {
  useLanguage();
  const api=useWorkspaceApi(), member=useMemberWorkspace();

  const [caseId,setCaseId]=useState(ui?.caseId||"");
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

      const response = ui?.cloud ? (mode==="case" ? await api("/cloud-search/"+encodeURIComponent(caseId),"POST",{question:question.trim()}) : await api("/shared-search","POST",{question:question.trim(),mode:mode==="judgments"?"judgment":mode==="law"?"law":"all"})) : mode === "judgments"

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

      <h1>{t("Legal Research")}</h1>

      <p>
        {ui?.cloud?t("Search Indian statutes, court judgments and your case documents."):t("Research Indian statutes and judgments from the local library.")}{" "+t("Verify amendments, dates and applicability.")}</p>

      <form className="research-card" onSubmit={search}>

        <div className="research-controls">

          {ui?.cloud?<><select aria-label={t("Research type")} disabled={busy} value={mode} onChange={e=>{setMode(e.target.value);setResult(null)}}>
            <option value="law">{t("Statutory sources")}</option><option value="judgments">{t("Judgments")}</option><option value="all">{t("All public sources")}</option><option value="case">{t("My case documents")}</option>
          </select>{mode==="case"&&<select aria-label={t("Select case")} disabled={busy} value={caseId} onChange={e=>{setCaseId(e.target.value);setResult(null)}}><option value="">{t("Select a case")}</option>{ui.cases.map(c=><option key={c.case_id} value={c.case_id}>{c.case_number}</option>)}</select>}</>:<select
            aria-label={t("Research type")}
            value={mode}
            disabled={busy}
            onChange={event => {
              setMode(event.target.value);
              setResult(null);
            }}
          >

            <option value="law">{member?t("Search uploaded sources"):t("Statutory sources")}</option>

            <option value="explain">{t("AI legal explanation")}</option>

            <option value="judgments">{member?t("Search case documents"):t("Similar judgments")}</option>

          </select>}

        </div>

        <textarea
          aria-label={t("Research question")}
          maxLength={ui?.cloud?500:undefined}
          placeholder={t("Example: Constitution Article 21")}
          value={question}
          disabled={busy}
          onChange={event => setQuestion(event.target.value)}
        />

        <button
          className="primary"
          disabled={busy || !question.trim() || (ui?.cloud&&mode==="case"&&!caseId)}
        >
          {busy ? t("Researching...") : t("Research")}
        </button>

      </form>

      {error && <p className="error">{uiMessage(error)}</p>}

      {result && (

        <div className="dashboard-panel">

          {(!ui?.cloud || result.status !== "retrieved") && <small>{t("Status:")+" "}{t(result.status || "Response received")}</small>}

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

                <summary>{t("Original research answer")}</summary>

                <div className="markdown">

                  <Markdown remarkPlugins={[remarkGfm]}>
                    {result.source_answer}
                  </Markdown>

                </div>

              </details>

          )}

          {Array.isArray(result.results) && !result.results.length && (
            <p>{t("No matching judgments found in the local collection.")}</p>
          )}

          {(result.results || []).map((judgment, index) => (

            <article
              className="source"
              key={judgment.judgment_id || index}
            >

              <h3>{judgment.title || t("Judgment")}</h3>

              {safeLink(judgment.source_url) && (

                <a
                  href={safeLink(judgment.source_url)}
                  target="_blank"
                  rel="noreferrer"
                >{t("Original judgment")}</a>

              )}

              {(judgment.matches || []).map((match, position) => (

                <div key={position}>

                  <p>{t("PDF page")+" "}{match.pdf_page}</p>

                  <blockquote>{match.excerpt}</blockquote>

                  {safeLink(match.source_url) && (

                    <a
                      href={safeLink(match.source_url)}
                      target="_blank"
                      rel="noreferrer"
                    >{t("Source page")}</a>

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

