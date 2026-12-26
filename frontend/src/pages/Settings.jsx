import ThemePicker from "../components/ThemePicker";
import { AiPrivacyText } from "../components/AiPrivacy";
import { useState } from "react";
import Markdown from "../components/WorkspaceMarkdown";
import remarkGfm from "remark-gfm";

import SourceCitation from "../components/SourceCitation";
import { useWorkspaceApi, useMemberWorkspace } from "../hooks/useWorkspaceApi";

export default function Settings({ ui }) {
  const api=useWorkspaceApi(), member=useMemberWorkspace();

  const [question, setQuestion] = useState("");
  const [language, setLanguage] = useState("mr");
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function test(event) {

    event.preventDefault();

    if (!question.trim() || busy) return;

    setBusy(true);
    setError("");
    setResult(null);

    try {

      const response = await api(
        "/advanced/multilingual",
        "POST",
        {
          question: question.trim(),
          language,
          input_language: "auto"
        }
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

      <h1>Settings</h1>

      <div className="dashboard-panel">

        <h2>Appearance</h2>
<ThemePicker />
<small>Your theme is saved in this browser.</small>

      </div>

      {ui.cloud&&<div className="dashboard-panel">
        <h2>Data & privacy</h2>
        <AiPrivacyText provider={ui.aiProvider} privateAllowed={ui.privateAiAllowed}/>
        {ui.aiProvider==="groq"&&ui.privateAiAllowed&&<label className="service-row">
          <span>Allow AI processing of relevant case excerpts and recent conversation</span>
          <input type="checkbox" checked={ui.privateAiConsent===true} onChange={e=>ui.changePrivateAiConsent(e.target.checked)}/>
        </label>}
        {ui.learningOwner===true&&<details className="ai-privacy-control">
          <summary>Service status</summary>
          <div className="service-row"><span>Workspace</span><small>{ui.online===null?"Checking":ui.online?"Ready":"Unavailable"}</small></div>
          <div className="service-row"><span>AI responses</span><small>{ui.workerOnline===null?"Checking":ui.workerOnline?"Configured":"Unavailable"}</small></div>
          <button className="outline" disabled={ui.busy} onClick={ui.refresh}>Refresh status</button>
        </details>}
      </div>}

      {!ui.cloud&&<div className="dashboard-panel">

        <h2>Backend Connection</h2>

        <div className="service-row">
          <span>FastAPI</span>
          <b>
            {ui.online
              ? "Online"
              : ui.online === null
                ? "Checking"
                : "Offline"}
          </b>
        </div>

        <div className="service-row">
          <span>Local AI service</span>
          <small>{ui.cloud?(ui.workerOnline?"Connected":ui.workerOnline===null?"Checking":"Unavailable"):"Accessed through FastAPI"}</small>
        </div>

        <button
          className="outline"
          disabled={ui.busy}
          onClick={ui.refresh}
        >
          Check backend again
        </button>

      </div>}

      {!ui.cloud&&<div className="dashboard-panel">

        <h2>Multilingual Test</h2>

        <p>
          Ask a standalone question in English, Hindi or Marathi.
          This test does not change your saved chats.
        </p>

        <form className="research-card" onSubmit={test}>

          <select
            aria-label="Answer language"
            disabled={busy}
            value={language}
            onChange={event => {
              setLanguage(event.target.value);
              setResult(null);
            }}
          >

            <option value="en">English</option>

            <option value="hi">Hindi</option>

            <option value="mr">Marathi</option>

          </select>

          <textarea
            aria-label="Language test question"
            value={question}
            disabled={busy}
            onChange={event => setQuestion(event.target.value)}
            placeholder="Enter a question to test translation"
          />

          <button
            className="primary"
            disabled={busy || !question.trim()}
          >
            {busy ? "Generating..." : "Test answer"}
          </button>

        </form>

        {error && <p className="error">{error}</p>}

        {result && (

          <div className="markdown">

            <small>
              Status: {result.status || "Returned"}
              {" | "}
              Translation: {result.translation_status || "Not requested"}
            </small>

            <Markdown remarkPlugins={[remarkGfm]}>
              {result.translated_answer ||
                result.answer ||
                "No answer returned."}
            </Markdown>

            {result.translation_error && (
              <p>{result.translation_error}</p>
            )}

            {result.translated_answer && result.answer && (

              <details>

                <summary>Original answer</summary>

                <Markdown>{result.answer}</Markdown>

              </details>

            )}

            <SourceCitation sources={result.sources || []} />

          </div>

        )}

      </div>}

    </section>
  );
}

