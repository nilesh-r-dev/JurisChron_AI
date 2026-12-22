import { useEffect, useState } from "react";
import { useWorkspaceApi, useMemberWorkspace } from "../hooks/useWorkspaceApi";

export default function Analytics() {
  const api=useWorkspaceApi(), member=useMemberWorkspace();

  const [metrics, setMetrics] = useState(null);
  const [duration, setDuration] = useState(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");

  async function load() {

    setBusy(true);
    setError("");

    const [m, d] = await Promise.allSettled([
      api("/advanced/evaluation/metrics"),
      api("/duration/health")
    ]);

    setMetrics(m.status === "fulfilled" ? m.value : null);

    setDuration(d.status === "fulfilled" ? d.value : null);

    setError(
      [m, d]
        .filter(x => x.status === "rejected")
        .map(x => x.reason.message)
        .join(" | ")
    );

    setBusy(false);
  }

  useEffect(() => {
    load();
  }, []);

  const evaluation = duration?.evaluation;

  const statuses = Object.entries(
    metrics?.saved_chat_statuses || {}
  );

  return (
    <section className="page">

      <div className="page-heading">
        <div>
          <h1>AI Analytics</h1>
          <p>{member?"Your private saved chat activity and feedback. Global metrics are owner-only.":"Measured service performance and model evaluation."}</p>
        </div>

        <button
          className="outline"
          onClick={load}
          disabled={busy}
        >
          {busy ? "Loading..." : "Refresh metrics"}
        </button>
      </div>

      {error && <p className="error">{error}</p>}

      <div className="stats-grid">

        {statuses.map(([status, count]) => (
          <div className="stat-card" key={status}>
            <small>
              Saved turns: {status.replaceAll("_", " ")}
            </small>
            <strong>{count}</strong>
          </div>
        ))}

      </div>

      <div className="dashboard-panel">

        {metrics?.feedback_counts&&<><h2>Private feedback</h2>{Object.entries(metrics.feedback_counts).map(([rating,count])=><div className="service-row" key={rating}><span>{rating==="up"?"Helpful":"Unhelpful"}</span><strong>{count}</strong></div>)}</>}
        <h2>HTTP Performance</h2>

        <div className="table-wrap">

          <table className="data-table">

            <thead>
              <tr>
                <th>Endpoint</th>
                <th>Requests</th>
                <th>Average ms</th>
                <th>Maximum ms</th>
                <th>HTTP errors</th>
              </tr>
            </thead>

            <tbody>

              {(metrics?.http_metrics || []).map((row, index) => (
                <tr key={index}>
                  <td>{row.route}</td>
                  <td>{row.requests}</td>
                  <td>{row.mean_ms}</td>
                  <td>{row.max_ms}</td>
                  <td>{row.http_errors}</td>
                </tr>
              ))}

            </tbody>

          </table>

        </div>

        {!metrics?.http_metrics?.length && (
          <p>No HTTP metrics returned yet.</p>
        )}

        <p>{metrics?.limitation ||
          "HTTP performance does not measure legal accuracy."}</p>

      </div>

      <div className="dashboard-panel">

        <h2>Saved Answer Verification</h2>

        {Object.entries(
          metrics?.saved_verification_statuses || {}
        ).map(([status, count]) => (

          <div className="service-row" key={status}>
            <span>{status.replaceAll("_", " ")}</span>
            <strong>{count}</strong>
          </div>

        ))}

      </div>

      <div className="dashboard-panel">

        <h2>Historical Duration Model</h2>

        {duration ? (
          <>

            <p>{duration.quality_status || duration.status}</p>

            {evaluation && (

              <div className="stats-grid">

                {Object.entries({
                  "Mean Absolute Error (days)": evaluation.mae_days,
                  "Root Mean Squared Error (days)": evaluation.rmse_days,
                  "R squared": evaluation.r2
                }).map(([label, value]) => (

                  <div className="stat-card" key={label}>
                    <small>{label}</small>
                    <strong>{value ?? "Unavailable"}</strong>
                  </div>

                ))}

              </div>

            )}

            <p>{duration.quality_warning}</p>
            <p>{duration.limitation}</p>

            <small>
              Research only. Not a forecast of a pending case.
            </small>

          </>
        ) : (
          <p>{busy ? "Loading..." : "Duration model unavailable."}</p>
        )}

      </div>

    </section>
  );
}

