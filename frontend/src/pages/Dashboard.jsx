import { t, useLanguage } from "../i18n/language.jsx";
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
  useLanguage();
  const api=useWorkspaceApi(), member=useMemberWorkspace();

  const [libraries, setLibraries] = useState({});
  const [loading, setLoading] = useState(true);

  async function load() {
    setLoading(true);

    const paths = [
      ["laws", "/law-library/health"],
      ["judgments", "/judgments/health"]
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
          <h1>{t("Your legal workspace")}</h1>
          <p>{t("Live statistics from your private workspace.")}</p>
        </div>

        <button
          className="outline"
          disabled={loading}
          onClick={load}
        >
          <RefreshCw size={16} />{t("Refresh statistics")}</button>

      </div>

      <div className="stats-grid">

        {stats.map(([Icon, label, value]) => (
          <div className="stat-card" key={label}>
            <Icon size={22} />
            <small>{t(label)}</small>
            <strong>
              {value ?? (loading ? "..." : t("Unavailable"))}
            </strong>
          </div>
        ))}

      </div>

    </section>
  );
}

