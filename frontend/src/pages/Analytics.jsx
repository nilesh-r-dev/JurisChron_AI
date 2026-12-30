import { t, useLanguage } from "../i18n/language.jsx";
import { useCallback, useEffect, useRef, useState } from "react";
import { useWorkspaceApi } from "../hooks/useWorkspaceApi";
import "./Analytics.css";

const STATUS_LABELS = {
  ok: "Completed answers",
  retrieved: "Source search results",
  report_ready: "Reports generated",
  draft: "Draft answers",
  partial: "Partial answers",
  not_found: "No matching source",
  unavailable: "Service unavailable",
  clarification_required: "Clarification requested",
  needs_review: "Needs review",
  running: "In progress",
  queued: "Queued",
  error: "Failed requests",
};

const STATUS_ORDER = Object.keys(STATUS_LABELS);
const numberFormat = new Intl.NumberFormat();
const formatCount = value => numberFormat.format(value);
const labelFor = key => t(STATUS_LABELS[key] || key.replace(/[_-]+/g, " ").replace(/^./, c => c.toUpperCase()));

function countEntries(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) return [];
  return Object.entries(value).flatMap(([key, raw]) => {
    const count = typeof raw === "number" || (typeof raw === "string" && /^\d+$/.test(raw)) ? Number(raw) : NaN;
    return Number.isSafeInteger(count) && count > 0 ? [[key, count]] : [];
  });
}

function CountCard({ label, value }) {
  useLanguage();
  return <div className="stat-card"><small>{t(label)}</small><strong>{formatCount(value)}</strong></div>;
}

function CountBreakdown({ entries, total, label }) {
  useLanguage();
  return <ul className="analytics-breakdown" aria-label={t(label)}>
    {entries.map(([key, count]) => (
      <li key={key}>
        <div className="analytics-breakdown-label">
          <span>{labelFor(key)}</span><strong>{formatCount(count)}</strong>
        </div>
        <div className="analytics-track" aria-hidden="true">
          <span style={{ width: `${total > 0 ? (count / total) * 100 : 0}%` }} />
        </div>
      </li>
    ))}
  </ul>;
}

function Feedback({ counts }) {
  useLanguage();
  const helpful = counts.find(([key]) => key === "up")?.[1] || 0;
  const unhelpful = counts.find(([key]) => key === "down")?.[1] || 0;
  if (!helpful && !unhelpful) return null;
  return <section className="dashboard-panel analytics-feedback">
    <h2>{t("Response feedback")}</h2>
    <CountBreakdown entries={[["helpful", helpful], ["unhelpful", unhelpful]]}
      total={helpful + unhelpful} label={t("Feedback ratings")} />
  </section>;
}

// Only render an optional panel when its corresponding API supplied actual
// measurements, never an empty table or a synthetic "unavailable" card.
// Kept separate from network state so rendering is easy to test.
export function AnalyticsContent({ metrics, duration, busy = false, error = "" }) {
  useLanguage();
  const statuses = countEntries(metrics?.saved_chat_statuses).sort(([a], [b]) => {
    const rank = key => STATUS_ORDER.includes(key) ? STATUS_ORDER.indexOf(key) : STATUS_ORDER.length;
    return rank(a) - rank(b) || a.localeCompare(b);
  });
  const ratings = countEntries(metrics?.feedback_counts).filter(([key]) => key === "up" || key === "down");
  const total = statuses.reduce((sum, [, n]) => sum + n, 0);
  const feedbackTotal = ratings.reduce((sum, [, n]) => sum + n, 0);
  const completed = statuses.find(([key]) => key === "ok")?.[1] || 0;
  const verification = countEntries(metrics?.saved_verification_statuses);
  const http = Array.isArray(metrics?.http_metrics) ? metrics.http_metrics.filter(row =>
    row && typeof row.route === "string" && Number.isFinite(row.requests) && row.requests > 0 &&
    [row.mean_ms, row.max_ms, row.http_errors].every(value => Number.isFinite(value) && value >= 0)
  ) : [];
  const evaluation = duration?.evaluation;
  const durationValues = duration?.status !== "unavailable" && evaluation ? [
    ["Mean absolute error (days)", evaluation.mae_days],
    ["Root mean squared error (days)", evaluation.rmse_days],
    ["R squared", evaluation.r2],
  ].filter(([, value]) => typeof value === "number" && Number.isFinite(value)) : [];
  const hasOptionalData = http.length > 0 || verification.length > 0 || durationValues.length > 0;
  const hasActivity = total > 0 || feedbackTotal > 0;
  const knownActivity = metrics && typeof metrics.saved_chat_statuses === "object" && metrics.saved_chat_statuses !== null;
  const knownFeedback = metrics && typeof metrics.feedback_counts === "object" && metrics.feedback_counts !== null;

  return <>
    {error && <p className="error analytics-error" role="alert">{error}{metrics ? " "+t("Showing last loaded activity.") : ""}</p>}
    {busy && !metrics && <p className="analytics-empty" role="status">{t("Loading analytics…")}</p>}
    {!busy && !error && metrics && !hasActivity && !hasOptionalData &&
      <p className="analytics-empty">{t("Your activity will appear here after you start a conversation.")}</p>}

    {hasActivity && <div className="stats-grid analytics-overview">
      {knownActivity && <CountCard label={t("Saved responses")} value={total} />}
      {knownActivity && <CountCard label={t("Completed answers")} value={completed} />}
      {knownFeedback && <CountCard label={t("Feedback submitted")} value={feedbackTotal} />}
    </div>}

    {(total > 0 || feedbackTotal > 0) && <div className="analytics-details">
      {total > 0 && <section className="dashboard-panel">
        <h2>{t("Response activity")}</h2>
        <CountBreakdown entries={statuses} total={total} label={t("Saved response outcomes")} />
      </section>}
      <Feedback counts={ratings} />
    </div>}

    {http.length > 0 && <section className="dashboard-panel">
      <h2>{t("HTTP performance")}</h2>
      <div className="table-wrap">
        <table className="data-table">
          <thead><tr><th>{t("Endpoint")}</th><th>{t("Requests")}</th><th>{t("Average ms")}</th><th>{t("Maximum ms")}</th><th>{t("HTTP errors")}</th></tr></thead>
          <tbody>{http.map((row, index) => <tr key={`${row.route}:${index}`}>
            <td>{row.route}</td><td>{row.requests}</td><td>{row.mean_ms}</td><td>{row.max_ms}</td><td>{row.http_errors}</td>
          </tr>)}</tbody>
        </table>
      </div>
    </section>}

    {verification.length > 0 && <section className="dashboard-panel">
      <h2>{t("Answer verification")}</h2>
      {verification.map(([status, count]) => <div className="service-row" key={status}>
        <span>{labelFor(status)}</span><strong>{formatCount(count)}</strong>
      </div>)}
    </section>}

    {durationValues.length > 0 && <section className="dashboard-panel">
      <h2>{t("Historical duration model")}</h2>
      <div className="stats-grid">
        {durationValues.map(([label, value]) => <div className="stat-card" key={label}>
          <small>{t(label)}</small><strong>{value}</strong>
        </div>)}
      </div>
      {duration.quality_warning && <p>{duration.quality_warning}</p>}
      {duration.limitation && <p>{duration.limitation}</p>}
      <small>{t("Historical evaluation, not a forecast of a pending case.")}</small>
    </section>}
  </>;
}

export default function Analytics() {
  useLanguage();
  const api = useWorkspaceApi();
  const [metrics, setMetrics] = useState(null);
  const [duration, setDuration] = useState(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const requestId = useRef(0);

  const load = useCallback(async () => {
    const id = ++requestId.current;
    setBusy(true);
    setError("");
    const [m, d] = await Promise.allSettled([
      api("/advanced/evaluation/metrics"),
      api("/duration/health"),
    ]);
    if (id !== requestId.current) return;
    if (m.status === "fulfilled" && m.value && typeof m.value === "object") {
      setMetrics(m.value);
    } else {
      setError("Could not refresh analytics. Please try again.");
    }
    // Duration health is optional; never present its absence as an error in
    // the activity dashboard. Clear old measurements if a new check fails.
    setDuration(d.status === "fulfilled" ? d.value : null);
    setBusy(false);
  }, [api]);

  useEffect(() => {
    setMetrics(null);
    setDuration(null);
    load();
    return () => { requestId.current++; };
  }, [load]);

  return <section className="page analytics-page">
    <div className="page-heading">
      <div><h1>{t("Analytics")}</h1><p>{t("Your saved responses and feedback.")}</p></div>
      <button className="outline" onClick={load} disabled={busy}>
        {busy ? t("Loading…") : t("Refresh")}
      </button>
    </div>
    <AnalyticsContent metrics={metrics} duration={duration} busy={busy} error={error} />
  </section>;
}
