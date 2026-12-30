import { t, useLanguage } from "../i18n/language.jsx";
import BrandLogo from "./BrandLogo";
import { useRef } from "react";
import { ResizeHandle, useWorkspaceLayout } from "../layouts/WorkspaceLayout";
import { FileText, Calendar, BookOpen, BarChart3, Settings } from "lucide-react";
import { NavLink } from "react-router-dom";
import {
  Scale,
  Plus,
  MessageSquare,
  FolderOpen,
  LayoutDashboard,
  RefreshCw
} from "lucide-react";

export default function Sidebar({
  sessions,
  active,
  busy,
  newChat,
  openChat,
  refresh, showLearning=true
}) {
  useLanguage();
  const {effective, change} = useWorkspaceLayout();
  const navigation = useRef(null);
  return (
    <aside className="sidebar" id="jc-workspace-sidebar">

      <div className="brand">
        <BrandLogo />
        <div>
          <strong>JurisChron AI</strong>
          <small>{t("Legal workspace")}</small>
        </div>
      </div>

      <button
        className="primary new-chat"
        disabled={busy}
        onClick={() => newChat()}
      >
        <Plus size={19} />{t("New conversation")}</button>

      <nav ref={navigation} id="jc-workspace-navigation">
      {showLearning&&<NavLink to="/learning-studio">{t("Learning Studio")}</NavLink>}
        <NavLink to="/" end>
          <MessageSquare size={18} />
          JurisChron AI
        </NavLink>

        <NavLink to="/cases">
          <FolderOpen size={18} />{t("Case Library")}</NavLink>

        <NavLink to="/dashboard">
          <LayoutDashboard size={18} />{t("Dashboard")}</NavLink>
      <NavLink to="/documents"><FileText size={18}/>{" "+t("Documents")}</NavLink>
<NavLink to="/timeline"><Calendar size={18}/>{" "+t("Timeline")}</NavLink>
<NavLink to="/legal-research"><BookOpen size={18}/>{" "+t("Legal Research")}</NavLink>
<NavLink to="/analytics"><BarChart3 size={18}/>{" "+t("Analytics")}</NavLink>
<NavLink to="/settings"><Settings size={18}/>{" "+t("Settings")}</NavLink>
</nav>

      <ResizeHandle className="jc-sidebar-section-splitter" orientation="horizontal" label={t("Resize navigation and chat history")}
        controls="jc-workspace-navigation" value={effective.navHeight} min={80} max={effective.navMax}
        getStartValue={() => navigation.current?.getBoundingClientRect().height ?? effective.navHeight}
        onChange={value => change("navHeight", value)} onReset={() => change("navHeight", null)}/>

      <div className="history-heading">{t("Chat History")}<button
          className="icon-button"
          disabled={busy}
          onClick={refresh}
          title={t("Refresh history")}
        >
          <RefreshCw size={16} />
        </button>
      </div>

      <div className="history">
        {sessions.length === 0 && (
          <small>{t("No saved conversations")}</small>
        )}

        {sessions.map(session => (
          <button
            key={session.session_id}
            disabled={busy}
            onClick={() => openChat(session.session_id)}
            className={
              "history-item " +
              (active?.session_id === session.session_id
                ? "selected"
                : "")
            }
          >
            <MessageSquare size={15} />
            <span>
              {session.title&&session.title!=="New conversation"?session.title:t("New conversation")}
            </span>
          </button>
        ))}
      </div>

      <div className="sidebar-footer">{t("Local AI workspace")}</div>

    </aside>
  );
}

