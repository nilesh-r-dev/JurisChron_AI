import { t, uiMessage, useLanguage } from "../i18n/language.jsx";
import { useMemberWorkspace } from "../hooks/useWorkspaceApi";
import { MemberCaseActions, MemberDocumentManager } from "../components/MemberCaseActions";
import { useRef } from "react";
import { FileText, ArrowRight, Upload } from "lucide-react";

export default function Cases({ ui }) {
  useLanguage();
  const member=useMemberWorkspace();
  const input = useRef(null);

  return (
    <section className="page">
    <MemberCaseActions ui={ui}/>

      <div className="page-heading">
        <div>
          <h1>{t("Saved cases")}</h1>
          <p>{t("Select a case to start a separate conversation.")}</p>
        </div>

        <input
          ref={input}
          type="file"
          multiple
          hidden
          accept={ui.cloud?".pdf,.docx,.txt,.jpg,.jpeg,.png,.webp":member?".pdf,.docx,.txt,.md,.csv":'.pdf,.docx,.txt,.jpg,.jpeg,.png'}
          onChange={event => {
            const files = Array.from(event.target.files);
            event.target.value = "";
            ui.upload(files);
          }}
        />

        <button
          className="primary"
          disabled={ui.busy}
          onClick={() => input.current.click()}
        >
          <Upload size={18} />{t("Upload documents")}</button>

      </div>

      {ui.pending && (
        <p className="loading">{uiMessage(ui.pending)}</p>
      )}

      {!ui.cases.length && <p>{t("No saved cases found.")}</p>}

      {ui.cloud && <MemberDocumentManager ui={ui} caseLibrary />}

      <div className="case-grid">

        {ui.cases.map(item => (
          <button
            key={item.case_id}
            className="case-card"
            disabled={ui.busy}
            onClick={() => ui.newChat(item.case_id)}
          >

            <FileText size={25} />

            <h3>{item.case_number || t("Unnumbered case")}</h3>

            <small>{item.case_id}</small>

            <p>
              {item.document_count ?? t("Unknown")}{" "+t("documents")}{" | "}
              {item.page_count ?? t("Unknown")}{" "+t("pages")}</p>

            <b>{t("Open case chat")}<ArrowRight size={16} />
            </b>

          </button>
        ))}

      </div>
    </section>
  );
}

