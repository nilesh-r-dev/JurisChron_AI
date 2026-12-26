import { useMemberWorkspace } from "../hooks/useWorkspaceApi";
import VoiceInput from "../components/VoiceInput";
import BrandLogo from "../components/BrandLogo";
import { useChat } from "../hooks/useChat";
import { useEffect, useRef } from "react";
import {
  Scale,
  Send,
  Paperclip,
  FolderOpen
} from "lucide-react";

import ChatMessage from "../components/ChatMessage";

export default function Chat() {
  const member=useMemberWorkspace();
  const ui = useChat();

  const files = useRef(null);
  const bottom = useRef(null);

  useEffect(() => {
    bottom.current?.scrollIntoView({
      behavior: "smooth"
    });
  }, [ui.messages, ui.pending]);

  const examples = ui.caseId
    ? [
        "Summarize this case in simple language.",
        "Who are the parties in this case?",
        "Which documents should I collect?",
        "Generate a case PDF report."
      ]
    : [
        "What is IPC Section 203?",
        "What is breach of contract?",
        "Explain machine learning simply.",
        "Find judgments about cheque dishonour."
      ];

  return (
    <>
      <div className="case-selector">
        <FolderOpen size={18} />

        <label htmlFor="case">Case context</label>

        <select
          id="case"
          value={ui.caseId}
          disabled={ui.busy || !!ui.active}
          onChange={event =>
            ui.setCaseId(event.target.value)
          }
        >
          <option value="">General conversation</option>

          {ui.caseId && !ui.cases.some(c => c.case_id === ui.caseId) && (
            <option value={ui.caseId}>{ui.caseId}</option>
          )}

          {ui.cases.map(item => (
            <option
              key={item.case_id}
              value={item.case_id}
            >
              {item.case_number || "Unnumbered case"} -
              {" "}{item.case_id.slice(0, 8)}
            </option>
          ))}
        </select>

        {ui.active && (
          <small>Start a new chat to change case</small>
        )}
      </div>

      <section className="conversation">

        {ui.messages.length === 0 && !ui.pending && (
          <div className="welcome">
            <BrandLogo large />

            <h1>How can I help you today?</h1>

            <p>
              Ask legal questions, analyze documents,
              research judgments or explore general knowledge.
            </p>

            <div className="examples">
              {examples.map(question => (
                <button
                  key={question}
                  disabled={ui.busy || ui.waiting}
                  onClick={() => ui.send(question)}
                >
                  {question}
                </button>
              ))}
            </div>
          </div>
        )}

        {ui.messages.map((message, index) => (
          <ChatMessage
            key={index}
            message={message}
          />
        ))}

        {ui.pending && (
          <div className="loading">
            <span className="spinner" />
            {ui.pending}
          </div>
        )}

        <div ref={bottom} />
      </section>

      <footer className="composer-area">

        <form
          className="composer"
          onSubmit={event => {
            event.preventDefault();
            ui.send(ui.question, ui.cloud);
          }}
        >

          <textarea
            aria-label="Your question"
            maxLength={ui.cloud?2000:undefined}
            placeholder="Ask anything..."
            value={ui.question}
            disabled={ui.busy||ui.waiting}
            onChange={event =>
              ui.setQuestion(event.target.value)
            }
            onKeyDown={event => {
              if (
                event.key === "Enter" &&
                !event.shiftKey &&
                !event.nativeEvent.isComposing
              ) {
                event.preventDefault();
                ui.send(ui.question, ui.cloud);
              }
            }}
          />

          <div className="composer-actions">
          {/* JC_CHAT_VOICE_V1 */}
          <VoiceInput
            value={ui.question}
            onText={ui.setQuestion}
            disabled={ui.busy}
            caseSelected={Boolean(ui.caseId || ui.active?.case_id)}
            contextKey={(ui.voiceContextRevision || 0) + "|" + (ui.active?.session_id || ui.active?.id || "") + "|" + (ui.caseId || "")}
          />

            <input
              type="file"
              multiple
              hidden
              ref={files}
              accept={ui.cloud?".pdf,.docx,.txt":member?".pdf,.docx,.txt,.md,.csv":'.pdf,.docx,.txt,.jpg,.jpeg,.png'}
              onChange={event => {
                const selected = Array.from(event.target.files);
                event.target.value = "";
                ui.upload(selected);
              }}
            />

            <button
              type="button"
              className="icon-button"
              title="Upload documents to a new case"
              disabled={ui.busy}
              onClick={() => files.current.click()}
            >
              <Paperclip size={21} />
            </button>

            <small>Upload creates a new case</small>

            {ui.cloud&&<button type="button" className="outline cloud-source-send" disabled={ui.busy || ui.waiting || !ui.question.trim()} onClick={()=>ui.send(ui.question, false)} title="Search sources without sending to Ollama">Search sources</button>}
            <button
              className={"primary send"+(ui.cloud?" cloud-ai-send":"")}
              disabled={ui.busy || ui.waiting || !ui.question.trim()}
              aria-label={ui.cloud?"Ask AI":"Send question"}
              aria-describedby={ui.cloud?"jc-ai-processing":undefined}
              title={ui.cloud?"Ask AI using the owner's Ollama computer":"Send question"}
            >
              <Send size={18} />{ui.cloud&&<span>Ask AI</span>}
            </button>

          </div>

        {ui.cloud&&<small id="jc-ai-processing" className="cloud-original-consent">Ask AI processes your question and relevant case/chat context on the owner's Ollama computer.</small>}
        </form>

        {!ui.cloud&&<small>AI-assisted research. Verify important facts and legal sources.</small>}

      </footer>
    </>
  );
}

