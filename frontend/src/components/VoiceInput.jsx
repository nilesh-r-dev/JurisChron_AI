import { t, uiMessage, useLanguage } from "../i18n/language.jsx";
import { useEffect, useRef, useState } from "react";
import { Mic, Square, ChevronDown, X, ShieldCheck } from "lucide-react";
import "./VoiceInput.css";

const LANGUAGES = [
  { id: "en-IN", short: "EN", name: "English (India)" },
  { id: "en-US", short: "EN", name: "English (US) — alternative on-device pack" },
  { id: "hi-IN", short: "HI", name: "Hindi" },
  { id: "mr-IN", short: "MR", name: "Marathi" },
];
const MAX_RECORD_MS = 45000;

function recognitionClass() {
  if (typeof window === "undefined") return null;
  return window.SpeechRecognition || window.webkitSpeechRecognition || null;
}

const errors = {
  "not-allowed": "Microphone permission was denied. Allow access in your browser settings.",
  "service-not-allowed": "The browser speech service is unavailable or blocked.",
  "no-speech": "No speech detected. Check your microphone and try again.",
  "audio-capture": "No usable microphone was found. Check your input device.",
  "network": "The browser speech service could not connect. Type your question or try on-device recognition.",
  "language-not-supported": "This speech language is not available in your browser. Try another language or install an on-device pack.",
  "aborted": "Voice input cancelled.",
};

export default function VoiceInput({
  value = "", onText, disabled = false, caseSelected = false, contextKey = "",
}) {
  useLanguage();
  const [language, setLanguage] = useState("en-IN");
  const [phase, setPhase] = useState("idle");
  const [panel, setPanel] = useState(false);
  const [allowService, setAllowService] = useState(false);
  const [pack, setPack] = useState("");
  const [message, setMessage] = useState("");
  const runRef = useRef(null);
  const installRef = useRef(null);
  const latest = useRef({});
  latest.current = { value, onText, disabled, caseSelected, contextKey };
  const busy = phase !== "idle";
  const local = caseSelected || !allowService;
  const selected = LANGUAGES.find(item => item.id === language);

  const abandon = (reason = "") => {
    const run = runRef.current;
    runRef.current = null;
    if (run) {
      clearTimeout(run.timer);
      try { run.recognition?.abort(); } catch { /* already ended */ }
    }
    installRef.current = null;
    setPhase("idle");
    if (reason) setMessage(reason);
  };

  useEffect(() => {
    // A case or session change, including a new chat, invalidates dictation.
    abandon();
    setMessage("");
    setAllowService(false);
    setPack("");
    setPanel(false);
  }, [contextKey, caseSelected]);

  useEffect(() => {
    if (disabled && (runRef.current || installRef.current)) {
      abandon("Voice input stopped because the chat is busy.");
    }
  }, [disabled]);

  useEffect(() => () => {
    const run = runRef.current;
    runRef.current = null;
    installRef.current = null;
    if (run) {
      clearTimeout(run.timer);
      try { run.recognition?.abort(); } catch { /* already ended */ }
    }
  }, []);

  function finish(run, errorMessage) {
    if (runRef.current !== run) return;
    runRef.current = null;
    clearTimeout(run.timer);
    setPhase("idle");
    if (errorMessage) {
      try { run.recognition?.abort(); } catch { /* already ended */ }
      setMessage(errorMessage);
      setPanel(true);
      return;
    }
    const text = Array.from(run.finalParts.entries())
      .sort((a, b) => a[0] - b[0])
      .map(([, part]) => part.trim()).filter(Boolean).join(" ").trim();
    const current = latest.current;
    if (!text) {
      setMessage("No speech recognized. Try again.");
      setPanel(true);
      return;
    }
    // Never write into a different conversation or overwrite a human edit.
    if (current.disabled || current.contextKey !== run.context ||
        current.value !== run.draft || (current.caseSelected && !run.local)) {
      setMessage("The conversation or draft changed. Dictation was not inserted. Please try again.");
      setPanel(true);
      return;
    }
    const base = String(run.draft || "");
    const separator = base && !/\s$/.test(base) ? " " : "";
    current.onText(base + separator + text);
    setMessage("Voice text added. Review it before sending.");
    setPanel(false);
  }

  async function start() {
    if (disabled || runRef.current || installRef.current) return;
    const Recognition = recognitionClass();
    setMessage("");
    setPack("");
    if (!Recognition) {
      setMessage("Voice recognition is not supported by this browser. Try a compatible browser or type your question.");
      setPanel(true);
      return;
    }
    const run = {
      recognition: null, timer: null, finalParts: new Map(),
      context: contextKey, draft: value, local, lang: language,
    };
    runRef.current = run;
    setPhase("preparing");
    try {
      const recognition = new Recognition();
      run.recognition = recognition;
      recognition.lang = run.lang;
      recognition.continuous = true;
      recognition.interimResults = false;
      recognition.maxAlternatives = 1;
      if (run.local) {
        if (!("processLocally" in recognition)) {
          finish(run, "On-device speech is not supported by this browser. In general chat only, you may explicitly allow the browser speech service.");
          return;
        }
        recognition.processLocally = true;
        if (typeof Recognition.available === "function") {
          const state = await Recognition.available({ langs: [run.lang], processLocally: true });
          if (runRef.current !== run) return;
          if (state !== "available") {
            setPack(state);
            finish(run, state === "downloadable"
              ? "An on-device language pack is required. Install it here, then click the microphone again."
              : state === "downloading"
              ? "The on-device language pack is downloading. Try again shortly."
              : "On-device recognition is unavailable for this language. Try English (US), install an available pack, or type your question.");
            return;
          }
        }
      } else {
        // The opt-in applies only to general chat, never a selected case.
        if (latest.current.caseSelected || run.context !== latest.current.contextKey) {
          finish(run, "Browser service transcription is not allowed in case chat.");
          return;
        }
        if ("processLocally" in recognition) recognition.processLocally = false;
      }
      if (runRef.current !== run || latest.current.disabled ||
          latest.current.contextKey !== run.context) {
        if (runRef.current === run) abandon();
        return;
      }
      recognition.onstart = () => {
        if (runRef.current !== run) return;
        setPhase("listening");
        setMessage("Listening… speak your question.");
        run.timer = setTimeout(() => {
          if (runRef.current !== run) return;
          setPhase("stopping");
          try { recognition.stop(); } catch { finish(run, "Voice recording ended."); }
        }, MAX_RECORD_MS);
      };
      recognition.onresult = event => {
        if (runRef.current !== run) return;
        for (let i = event.resultIndex; i < event.results.length; i++) {
          const result = event.results[i];
          if (result.isFinal && result[0]?.transcript) {
            run.finalParts.set(i, result[0].transcript);
          }
        }
      };
      recognition.onerror = event => {
        finish(run, errors[event.error] || "Speech recognition failed. Try again or type your question.");
      };
      recognition.onend = () => finish(run);
      setPanel(true);
      recognition.start();
    } catch {
      finish(run, "Could not start voice recognition. Check microphone access and browser language support.");
    }
  }

  function stop() {
    const run = runRef.current;
    if (!run) return;
    if (phase === "preparing") {
      abandon("Voice input cancelled.");
      return;
    }
    if (phase === "stopping") return;
    setPhase("stopping");
    setMessage("Finishing transcription…");
    try { run.recognition.stop(); }
    catch { finish(run); }
  }

  async function installPack() {
    const Recognition = recognitionClass();
    if (!Recognition || typeof Recognition.install !== "function" || busy || disabled) {
      setMessage("Language pack installation is unavailable in this browser.");
      return;
    }
    // Installation does not record or send microphone audio.
    const token = {};
    installRef.current = token;
    setPhase("installing");
    setMessage("Downloading the browser's on-device language pack…");
    try {
      const ok = await Recognition.install({ langs: [language], processLocally: true });
      if (installRef.current !== token) return;
      setPack(ok ? "available" : "downloadable");
      setMessage(ok ? "Language pack installed. Click the microphone to speak." : "Language pack could not be installed.");
    } catch {
      if (installRef.current === token) setMessage("Language pack installation failed.");
    } finally {
      if (installRef.current === token) {
        installRef.current = null;
        setPhase("idle");
      }
    }
  }

  const recording = phase === "listening" || phase === "stopping";
  return (
    <div className="jc-voice" onKeyDown={e => {
      if (e.key === "Escape") {
        if (runRef.current) abandon("Voice input cancelled.");
        setPanel(false);
      }
    }}>
      <div className="jc-voice-controls">
        <button type="button"
          className={"jc-voice-mic icon" + (recording ? " jc-voice-recording" : "")}
          disabled={disabled || phase === "installing" || phase === "stopping"}
          aria-label={busy && phase !== "installing" ? t("Stop voice input") : t("Start voice input")}
          aria-pressed={recording}
          title={recording ? t("Stop voice input") : t("Dictate a question")}
          onClick={runRef.current ? stop : start}>
          {recording ? <Square size={17} fill="currentColor" /> : <Mic size={20}/>}
        </button>
        <button type="button" className="jc-voice-language" aria-label={t("Voice settings")}
          title={t("Voice language and privacy")} aria-expanded={panel} onClick={() => setPanel(v => !v)}>
          <span>{selected.short}</span><ChevronDown size={13} />
        </button>
      </div>
      {panel && <div className="jc-voice-panel" role="group" aria-label={t("Voice input settings")}>
        <div className="jc-voice-head">
          <strong>{t("Voice input")}</strong>
          <button type="button" className="icon" aria-label={t("Close voice settings")} onClick={() => setPanel(false)}><X size={16}/></button>
        </div>
        <label className="jc-voice-label" htmlFor="jc-voice-language">{t("Speech language")}</label>
        <select id="jc-voice-language" value={language}
          disabled={busy || disabled} onChange={e => { setLanguage(e.target.value); setPack(""); setMessage(""); }}>
          {LANGUAGES.map(item => <option key={item.id} value={item.id}>{t(item.name)}</option>)}
        </select>
        <p className="jc-voice-private"><ShieldCheck size={16}/>{local ? t("On-device recognition only") : t("Browser speech service allowed")}</p>
        {!caseSelected && <label className="jc-voice-consent">
          <input type="checkbox" checked={allowService} disabled={busy || disabled}
            onChange={e => { setAllowService(e.target.checked); setPack(""); setMessage(""); }}/>
          <span>{t("Allow the browser speech service. Audio may be sent online; do not dictate confidential information.")}</span>
        </label>}
        {caseSelected && <p className="jc-voice-notice">{t("Case conversations use local speech only.")}</p>}
        {local && pack === "downloadable" && typeof recognitionClass()?.install === "function" &&
          <button type="button" className="outline jc-voice-pack" disabled={busy || disabled} onClick={installPack}>{t("Install language pack")}</button>}
        {message && <p className="jc-voice-status" role="status" aria-live="polite">{uiMessage(message)}</p>}
        {runRef.current && <button type="button" className="outline jc-voice-cancel"
          onClick={() => abandon("Voice input cancelled.")}>{t("Cancel recording")}</button>}
        {!message && <p className="jc-voice-notice">{t("Dictation fills your question box. Nothing is sent until you submit it.")}</p>}
      </div>}
      {!panel && (recording || message) && <span className="jc-voice-hidden-status" role="status">{recording ? t("Recording voice") : t(message)}</span>}
    </div>
  );
}
