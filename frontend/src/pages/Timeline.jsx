import { useEffect, useState } from "react";
import { useWorkspaceApi, useMemberWorkspace } from "../hooks/useWorkspaceApi";

export default function Timeline({ ui }) {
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
      event.source_reference
    ]
      .join(" ")
      .toLowerCase()
      .includes(query.toLowerCase())

  );

  return (
    <section className="page">

      <h1>Case Timeline</h1>

      <p>
        {member?"Dated passages from your private uploaded documents. Review the source before treating a date as a case event.":"Chronological events extracted from uploaded documents."}
      </p>

      <div className="research-controls">

        <select
          aria-label="Select case"
          value={id}
          onChange={event => setId(event.target.value)}
        >

          <option value="">Select a case</option>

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

        <input
          placeholder="Filter timeline..."
          value={query}
          onChange={event => setQuery(event.target.value)}
        />

        {id && (

          <button
            className="outline"
            disabled={ui.busy}
            onClick={() => ui.newChat(id)}
          >
            Open case chat
          </button>

        )}

      </div>

      {error && <p className="error">{error}</p>}

      {loading && <p className="loading">Loading timeline...</p>}

      {id && !loading && !error && (
        <p>{visible.length} of {events.length} recorded events</p>
      )}

      <div className="timeline-list">

        {visible.map((event, index) => (

          <article className="timeline-entry" key={index}>

            <time>
              {event.date || event.date_iso || "Undated"}
            </time>

            <h3>{event.event || "Event not specified"}</h3>

            <small>

              {event.source_document || "Source not specified"}

              {event.source_reference
                ? " | " + event.source_reference
                : ""}

            </small>

            {event.source_text &&
              event.source_text !== event.event && (

                <details>

                  <summary>Source passage</summary>

                  <p>{event.source_text}</p>

                </details>

              )}

          </article>

        ))}

      </div>

    </section>
  );
}
