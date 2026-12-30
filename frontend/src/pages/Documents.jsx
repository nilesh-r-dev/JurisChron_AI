import { t, uiMessage, useLanguage } from "../i18n/language.jsx";
import { useState as useMemberPageRevision } from "react";
import { MemberDocumentManager } from "../components/MemberCaseActions";
import { useEffect, useRef, useState } from "react";
import { useWorkspaceApi, useMemberWorkspace } from "../hooks/useWorkspaceApi";

function Documents({ ui }) {
  useLanguage();
  const api=useWorkspaceApi(true), member=useMemberWorkspace();

  const [id, setId] = useState(ui.caseId || "");
  const [pages, setPages] = useState([]);
  const [selected, setSelected] = useState(null);
  const [details, setDetails] = useState([]);
  const [loading, setLoading] = useState(false);
  const [reading, setReading] = useState(false);
  const [error, setError] = useState("");
  const [detailError, setDetailError] = useState("");

  const input = useRef(null);

  useEffect(() => {

    let ignore = false;

    setPages([]);
    setSelected(null);
    setDetails([]);
    setError("");
    setLoading(!!id);

    if (id) {
      api("/document-pages/" + encodeURIComponent(id))
        .then(result => {
          if (!ignore) setPages(result.pages || []);
        })
        .catch(error => {
          if (!ignore) setError(error.message);
        })
        .finally(() => {
          if (!ignore) setLoading(false);
        });
    }

    return () => { ignore = true; };

  }, [id]);

  useEffect(() => {

    let ignore = false;

    setDetails([]);
    setDetailError("");
    setReading(!!id && selected !== null);

    if (id && selected !== null) {

      api(
        "/document-pages/" +
        encodeURIComponent(id) +
        "/" + selected
      )
        .then(result => {
          if (!ignore) setDetails(result.results || []);
        })
        .catch(error => {
          if (!ignore) setDetailError(error.message);
        })
        .finally(() => {
          if (!ignore) setReading(false);
        });

    }

    return () => { ignore = true; };

  }, [id, selected]);

  const hasDocx = pages.some(page => page.file_type === "docx");

  return (
    <section className="page">

      <div className="page-heading">

        <div>
          <h1>{t("Documents")}</h1>
          <p>{member?t("Inspect extracted document and image text."):t("Inspect extracted PDF pages, OCR text and document records.")}</p>
        </div>

        <input
          ref={input}
          hidden
          type="file"
          multiple
          accept={ui.cloud?".pdf,.docx,.txt,.jpg,.jpeg,.png,.webp":member?".pdf,.docx,.txt,.md,.csv":'.pdf,.docx,.txt,.png,.jpg,.jpeg'}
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
        >{t("Upload documents")}</button>

      </div>

      <div className="research-controls">

        <select
          aria-label={t("Select case")}
          value={id}
          onChange={event => {
            setSelected(null);
            setId(event.target.value);
          }}
        >

          <option value="">{t("Select a case")}</option>

          {ui.cases.map(item => (

            <option
              key={item.case_id}
              value={item.case_id}
            >
              {item.case_number || t("Unnumbered case")} -
              {" "}{item.case_id.slice(0, 8)}
            </option>

          ))}

        </select>

        {id && (

          <button
            className="outline"
            disabled={ui.busy}
            onClick={() => ui.newChat(id)}
          >{t("Ask about documents")}</button>

        )}

      </div>

      {ui.pending && <p className="loading">{uiMessage(ui.pending)}</p>}

      {loading && <p className="loading">{t("Loading document records...")}</p>}

      {error && <p className="error">{uiMessage(error)}</p>}

      {id && !loading && !error && (
        <p>{pages.length}{" "+t("extracted records")}</p>
      )}

      {hasDocx && (
        <small>{t("The page-reading API uses paragraph numbers in cases containing DOCX files. Other records remain listed.")}</small>
      )}

      {!!pages.length && (

        <div className="table-wrap">

          <table className="data-table">

            <thead>
              <tr>
                <th>{t("Document")}</th>
                <th>{t("Reference")}</th>
                <th>{t("Lines")}</th>
                <th>{t("Read")}</th>
              </tr>
            </thead>

            <tbody>

              {pages.map((page, index) => {

                const number = hasDocx
                  ? (page.file_type === "docx"
                      ? page.paragraph_number : null)
                  : page.page_number;

                const reference =
                  page.paragraph_number != null
                    ? "Paragraph " + page.paragraph_number
                    : page.page_number != null
                      ? "Page " + page.page_number
                      : page.row_number != null
                        ? "Table row " + page.row_number
                        : "Record";

                return (

                  <tr key={index}>

                    <td>{page.filename || t("Unnamed document")}</td>

                    <td>{reference}</td>

                    <td>{page.total_lines ?? "-"}</td>

                    <td>
                      <button
                        className="outline"
                        disabled={number == null || reading}
                        onClick={() => setSelected(number)}
                      >{t("Read text")}</button>
                    </td>

                  </tr>

                );
              })}

            </tbody>

          </table>

        </div>

      )}

      {reading && <p className="loading">{t("Loading source text...")}</p>}

      {detailError && <p className="error">{detailError}</p>}

      {details.map((page, index) => (

        <article className="dashboard-panel" key={index}>

          <h3>{page.filename || t("Extracted record")}</h3>

          <p>{t("Page / paragraph")}{" "}
            {page.page_number ?? page.paragraph_number ?? selected}
          </p>

          <pre className="record-text">

            {Array.isArray(page.lines)

              ? page.lines.map(line =>
                  typeof line === "string"
                    ? line
                    : line.text || ""
                ).join("\n")

              : page.text || t("No extracted text returned.")

            }

          </pre>

        </article>

      ))}

    </section>
  );
}

export default function DocumentsWithMemberTools(props){
  useLanguage();const member=useMemberWorkspace();const [revision,setRevision]=useMemberPageRevision(0);return <>{member&&<MemberDocumentManager ui={props.ui} legacyRecords={true} onChanged={()=>setRevision(v=>v+1)}/>}<Documents key={revision} {...props}/></>;}

