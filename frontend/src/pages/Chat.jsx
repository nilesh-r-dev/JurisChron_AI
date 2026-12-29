import { useMemberWorkspace } from "../hooks/useWorkspaceApi";
import VoiceInput from "../components/VoiceInput";
import { ResizeHandle, useWorkspaceLayout } from "../layouts/WorkspaceLayout";
import BrandLogo from "../components/BrandLogo";
import { useChat } from "../hooks/useChat";
import { useEffect, useRef } from "react";
import {
  Scale,
  Send,
  Paperclip,
  FolderOpen,
  ArrowUpRight
} from "lucide-react";

import ChatMessage from "../components/ChatMessage";
import "./ChatWelcome.css";

export default function Chat() {
  const member=useMemberWorkspace();
  const ui = useChat();
  const { effective, change } = useWorkspaceLayout();
  const composer = useRef(null);
  const input = useRef(null);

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
        "Analyze my case: strengths, weaknesses and documents needed.",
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
          disabled={ui.busy || ui.waiting}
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
          <small>Changing context starts a new conversation</small>
        )}
      </div>

      <section className="conversation" id="jc-conversation">

        {ui.messages.length === 0 && !ui.pending && (
          <div className="welcome jc-royal-welcome">
            <div className="jc-welcome-hero">
              <div className="jc-welcome-content">
                <BrandLogo large />
                <h1>How can I help <em>you today?</em></h1>
                <p>
                  Ask legal questions, analyze documents,
                  research judgments or explore general knowledge.
                </p>
              </div>
            </div>

            <div className="examples">
              {examples.map(question => (
                <button
                  key={question}
                  disabled={ui.busy || ui.waiting}
                  onClick={() => ui.send(question, ui.cloud&&ui.aiProvider==="groq")}
                >
                  <span>{question}</span><ArrowUpRight size={16} aria-hidden="true"/>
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
          ref={composer}
          onSubmit={event => {
            event.preventDefault();
            ui.send(ui.question, ui.cloud);
          }}
        >

          <ResizeHandle className="jc-chat-width-splitter" label="Resize chat width" controls="jc-conversation"
            value={effective.chatWidth} min={320} max={effective.chatMax} scale={2}
            getStartValue={() => composer.current?.getBoundingClientRect().width ?? effective.chatWidth}
            onChange={value => change("chatWidth", value)} onReset={() => change("chatWidth", 850)}/>
          <ResizeHandle className="jc-composer-height-splitter" orientation="horizontal" label="Resize message input"
            controls="jc-message-input" value={effective.composerHeight} min={45} max={effective.composerMax} scale={-1}
            getStartValue={() => input.current?.getBoundingClientRect().height ?? effective.composerHeight}
            onChange={value => change("composerHeight", value)} onReset={() => change("composerHeight", 65)}/>
          <textarea
            ref={input}
            id="jc-message-input"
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

          <div className={"composer-actions"+(ui.cloud?" cloud-composer-actions":"")}>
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
              accept={ui.cloud?".pdf,.docx,.txt,.jpg,.jpeg,.png,.webp":member?".pdf,.docx,.txt,.md,.csv":'.pdf,.docx,.txt,.jpg,.jpeg,.png'}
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

            {!ui.cloud&&<small>Upload creates a new case</small>}

            {ui.cloud&&<button type="button" className="outline cloud-source-send" disabled={ui.busy || ui.waiting || !ui.question.trim()} onClick={()=>ui.send(ui.question, false)} title="Search sources without AI processing">Search sources</button>}
            <button
              className={"primary send"+(ui.cloud?" cloud-ai-send":"")}
              disabled={ui.busy || ui.waiting || !ui.question.trim()}
              aria-label={ui.cloud?"Ask AI":"Send question"}
              title={ui.cloud?"Ask AI":"Send question"}
            >
              <Send size={18} />{ui.cloud&&<span>Ask AI</span>}
            </button>

          </div>

        </form>

        {!ui.cloud&&<small>AI-assisted research. Verify important facts and legal sources.</small>}

      </footer>
    </>
  );
}

