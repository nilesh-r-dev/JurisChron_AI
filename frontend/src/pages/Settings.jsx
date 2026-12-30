import { t, uiMessage, useLanguage, LanguageSettings } from "../i18n/language.jsx";
import { Check, ChevronRight, LogOut, UserRound } from "lucide-react";
import ThemePicker from "../components/ThemePicker";
import { LayoutSettings } from "../layouts/WorkspaceLayout";
import { useWorkspaceAccountActions } from "../components/AuthGate";
import "./Settings.css";
import { useState } from "react";
import Markdown from "../components/WorkspaceMarkdown";
import remarkGfm from "remark-gfm";

import SourceCitation from "../components/SourceCitation";
import { useWorkspaceApi } from "../hooks/useWorkspaceApi";

export default function Settings({ ui }) {
  useLanguage();
  const api = useWorkspaceApi();
  const account = useWorkspaceAccountActions();
  const user = account?.user;
  const profileName = user?.profile?.name || user?.name || t("User profile");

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

      <h1>{t("Settings")}</h1>

      {user && <div className="dashboard-panel jc-settings-panel">
        <h2>{t("Account")}</h2>
        <div className="jc-settings-list">
          <button type="button" className="jc-settings-action" onClick={account.openProfile}>
            <span className="jc-settings-icon"><UserRound size={20} /></span>
            <span className="jc-settings-copy">
              <strong>{t("User profile")}</strong>
              <span>{profileName}</span>
              <small>{user.email}</small>
            </span>
            <span className="jc-settings-action-label">{t("Edit profile")}</span>
            <ChevronRight className="jc-settings-chevron" size={18} aria-hidden="true" />
          </button>
          <div className="jc-settings-account-row">
            <span className="jc-settings-icon"><Check size={20} /></span>
            <span className="jc-settings-copy">
              <strong>{t("Login")}</strong>
              <small>{t("Signed in")}</small>
            </span>
            <span className="jc-settings-tick" aria-hidden="true"><Check size={16} /></span>
          </div>
          <button type="button" className="jc-settings-action jc-settings-logout" disabled={account.signingOut} onClick={account.logout}>
            <span className="jc-settings-icon"><LogOut size={20} /></span>
            <span className="jc-settings-copy">
              <strong>{account.signingOut ? t("Signing out…") : t("Log out")}</strong>
              <small>{t("Sign in again or switch accounts")}</small>
            </span>
            <ChevronRight className="jc-settings-chevron" size={18} aria-hidden="true" />
          </button>
        </div>
        {ui.cloud && ui.aiProvider === "groq" && ui.privateAiAllowed && <label className="jc-settings-consent" style={{ marginTop: 14 }}>
          <input type="checkbox" checked={ui.privateAiConsent === true} onChange={e => ui.changePrivateAiConsent(e.target.checked)} />
          <span>{t("Allow Groq to process relevant case excerpts and recent conversation")}</span>
        </label>}
      </div>}

      <div className="dashboard-panel jc-settings-panel">
        <h2>{t("Themes")}</h2>
        <ThemePicker />
        <small>{t("Your theme is saved in this browser.")}</small>
      </div>

      <LanguageSettings />
      <LayoutSettings />

      {!ui.cloud&&<div className="dashboard-panel">

        <h2>{t("Backend Connection")}</h2>

        <div className="service-row">
          <span>{t("FastAPI")}</span>
          <b>
            {ui.online
              ? t("Online")
              : ui.online === null
                ? t("Checking")
                : t("Offline")}
          </b>
        </div>

        <div className="service-row">
          <span>{t("Local AI service")}</span>
          <small>{ui.cloud?(ui.workerOnline?"Connected":ui.workerOnline===null?"Checking":"Unavailable"):t("Accessed through FastAPI")}</small>
        </div>

        <button
          className="outline"
          disabled={ui.busy}
          onClick={ui.refresh}
        >{t("Check backend again")}</button>

      </div>}

      {!ui.cloud&&<div className="dashboard-panel">

        <h2>{t("Multilingual Test")}</h2>

        <p>{t("Ask a standalone question in English, Hindi or Marathi. This test does not change your saved chats.")}</p>

        <form className="research-card" onSubmit={test}>

          <select
            aria-label={t("Answer language")}
            disabled={busy}
            value={language}
            onChange={event => {
              setLanguage(event.target.value);
              setResult(null);
            }}
          >

            <option value="en">{t("English")}</option>

            <option value="hi">{t("Hindi")}</option>

            <option value="mr">{t("Marathi")}</option>

          </select>

          <textarea
            aria-label={t("Language test question")}
            value={question}
            disabled={busy}
            onChange={event => setQuestion(event.target.value)}
            placeholder={t("Enter a question to test translation")}
          />

          <button
            className="primary"
            disabled={busy || !question.trim()}
          >
            {busy ? t("Generating...") : t("Test answer")}
          </button>

        </form>

        {error && <p className="error">{uiMessage(error)}</p>}

        {result && (

          <div className="markdown">

            <small>{t("Status:")+" "}{t(result.status || "Returned")}
              {" | "}{t("Translation:")+" "}{t(result.translation_status || "Not requested")}
            </small>

            <Markdown remarkPlugins={[remarkGfm]}>
              {result.translated_answer ||
                result.answer ||
                t("No answer returned.")}
            </Markdown>

            {result.translation_error && (
              <p>{result.translation_error}</p>
            )}

            {result.translated_answer && result.answer && (

              <details>

                <summary>{t("Original answer")}</summary>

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

