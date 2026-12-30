import { t, uiMessage, useLanguage } from "../i18n/language.jsx";
import { useEffect, useState } from "react";
import { useWorkspaceApi, useMemberWorkspace } from "../hooks/useWorkspaceApi";

export default function Timeline({ ui }) {
  useLanguage();
  const api=useWorkspaceApi(), member=useMemberWorkspace();

  const [id, setId] = useState(ui.caseId || "");
  const [events, setEvents] = useState([]);
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {

    let ignore = false;

    setEvents([]);
    setError("");
    setLoading(!!id);

    if (id) {

      api("/timeline/" + encodeURIComponent(id))

        .then(result => {

          if (!ignore) {
            setEvents(result.timeline || []);
          }

        })

        .catch(error => {

          if (!ignore) {
            setError(error.message);
          }

        })

        .finally(() => {

          if (!ignore) {
            setLoading(false);
          }

        });

    }

    return () => { ignore = true; };

  }, [id]);

  const visible = events.filter(event =>

    [
      event.date,
      event.event,
      event.source_document,
      event.source_reference,
      event.description
    ]
      .join(" ")
      .toLowerCase()
      .includes(query.toLowerCase())

  );

  return (
    <section className="page">

      <h1>{t("Case Timeline")}</h1>

      <p>
        {member?t("Key dates and events from your case documents, arranged chronologically."):t("Chronological events extracted from uploaded documents.")}
      </p>

      <div className="research-controls">

        <select
          aria-label={t("Select case")}
          value={id}
          onChange={event => setId(event.target.value)}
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

        <input
          placeholder={t("Filter timeline...")}
          value={query}
          onChange={event => setQuery(event.target.value)}
        />

        {id && (

          <button
            className="outline"
            disabled={ui.busy}
            onClick={() => ui.newChat(id)}
          >{t("Open case chat")}</button>

        )}

      </div>

      {error && <p className="error">{uiMessage(error)}</p>}

      {loading && <p className="loading">{t("Loading timeline...")}</p>}

      {id && !loading && !error && (
        <p>{visible.length}{" "+t("of")+" "}{events.length} {member ? t("case dates") : t("recorded events")}</p>
      )}

      <div className="timeline-list">

        {visible.map((event, index) => (

          <article className="timeline-entry" key={member ? event.date : index}>

            <time>
              {event.date || event.date_iso || t("Undated")}
            </time>

            <h3>{event.event || t("Event not specified")}</h3>

            {event.description && <p style={{lineHeight: 1.65, margin: "8px 0 12px"}}>{event.description}</p>}

            <small>

              {event.source_document || t("Source not specified")}

              {event.source_reference
                ? " | " + event.source_reference
                : ""}

            </small>

            {Array.isArray(event.sources) && event.sources.length > 0 ? (
                <details>
                  <summary>{t("View sources (")}{event.sources.length})</summary>
                  {event.sources.map((source, i) => <div key={i} style={{marginTop: 12}}><small>{source.source_document} · {source.source_reference}</small><p style={{whiteSpace: "pre-wrap"}}>{source.source_text}</p></div>)}
                </details>
              ) : event.source_text &&
              event.source_text !== event.event && (

                <details>

                  <summary>{t("Source passage")}</summary>

                  <p>{event.source_text}</p>

                </details>

              )}

          </article>

        ))}

      </div>

    </section>
  );
}
