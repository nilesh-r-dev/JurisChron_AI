import { useEffect, useState } from "react";
import {
  MessageSquare,
  FolderOpen,
  BookOpen,
  Scale,
  RefreshCw
} from "lucide-react";

import { useWorkspaceApi, useMemberWorkspace } from "../hooks/useWorkspaceApi";

export default function Dashboard({ ui }) {
  const api=useWorkspaceApi(), member=useMemberWorkspace();

  const [libraries, setLibraries] = useState({});
  const [loading, setLoading] = useState(true);

  async function load() {
    setLoading(true);

    const paths = [
      ["laws", "/law-library/health"],
      ["judgments", "/judgments/health"],
      ["advanced", "/advanced/health"]
    ];

    const results = await Promise.allSettled(
      paths.map(([, path]) => api(path))
    );

    setLibraries(
      Object.fromEntries(
        paths.map(([name], index) => [
          name,
          results[index].status === "fulfilled"
            ? results[index].value
            : null
        ])
      )
    );

    setLoading(false);
  }

  useEffect(() => {
    load();
  }, []);

  const stats = [
    [FolderOpen, "Saved cases", ui.cases.length],
    [MessageSquare, "Conversations", ui.totalChats],
    [BookOpen, member?"Uploaded documents":"Law documents", member?libraries.laws?.private_documents:libraries.laws?.law_books],
    [Scale, member?"Private case folders":"Judgments", member?libraries.judgments?.private_cases:libraries.judgments?.judgments]
  ];

  return (
    <section className="page">

      <div className="page-heading">

        <div>
          <h1>Your legal workspace</h1>
          <p>Live statistics from your private workspace.</p>
        </div>

        <button
          className="outline"
          disabled={loading}
          onClick={load}
        >
          <RefreshCw size={16} />
          Refresh libraries
        </button>

      </div>

      <div className="stats-grid">

        {stats.map(([Icon, label, value]) => (
          <div className="stat-card" key={label}>
            <Icon size={22} />
            <small>{label}</small>
            <strong>
              {value ?? (loading ? "..." : "Unavailable")}
            </strong>
          </div>
        ))}

      </div>

      <div className="dashboard-panel">
        <h2>Research libraries</h2>

        {[
          [member?"Private documents":"Statute library", libraries.laws],
          [member?"Private case library":"Judgment library", libraries.judgments],
          [member?"Private workspace services":"Advanced services", libraries.advanced]
        ].map(([name, data]) => (
          <div className="service-row" key={name}>

            <span>{name}</span>

            <span className={
              data?.status === "ok"
                ? "service-ready"
                : "service-offline"
            }>
              {loading
                ? "Checking..."
                : data?.status || "Unavailable"}
            </span>

          </div>
        ))}

        <small>
          Service availability does not measure AI answer accuracy.
        </small>

      </div>
    </section>
  );
}

