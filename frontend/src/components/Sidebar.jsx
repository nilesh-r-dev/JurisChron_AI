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
  const {effective, change} = useWorkspaceLayout();
  const navigation = useRef(null);
  return (
    <aside className="sidebar" id="jc-workspace-sidebar">

      <div className="brand">
        <BrandLogo />
        <div>
          <strong>JurisChron AI</strong>
          <small>Legal workspace</small>
        </div>
      </div>

      <button
        className="primary new-chat"
        disabled={busy}
        onClick={() => newChat()}
      >
        <Plus size={19} />
        New conversation
      </button>

      <nav ref={navigation} id="jc-workspace-navigation">
      {showLearning&&<NavLink to="/learning-studio">Learning Studio</NavLink>}
        <NavLink to="/" end>
          <MessageSquare size={18} />
          JurisChron AI
        </NavLink>

        <NavLink to="/cases">
          <FolderOpen size={18} />
          Case Library
        </NavLink>

        <NavLink to="/dashboard">
          <LayoutDashboard size={18} />
          Dashboard
        </NavLink>
      <NavLink to="/documents"><FileText size={18}/> Documents</NavLink>
<NavLink to="/timeline"><Calendar size={18}/> Timeline</NavLink>
<NavLink to="/legal-research"><BookOpen size={18}/> Legal Research</NavLink>
<NavLink to="/analytics"><BarChart3 size={18}/> Analytics</NavLink>
<NavLink to="/settings"><Settings size={18}/> Settings</NavLink>
</nav>

      <ResizeHandle className="jc-sidebar-section-splitter" orientation="horizontal" label="Resize navigation and chat history"
        controls="jc-workspace-navigation" value={effective.navHeight} min={80} max={effective.navMax}
        getStartValue={() => navigation.current?.getBoundingClientRect().height ?? effective.navHeight}
        onChange={value => change("navHeight", value)} onReset={() => change("navHeight", null)}/>

      <div className="history-heading">
        Chat History
        <button
          className="icon-button"
          disabled={busy}
          onClick={refresh}
          title="Refresh history"
        >
          <RefreshCw size={16} />
        </button>
      </div>

      <div className="history">
        {sessions.length === 0 && (
          <small>No saved conversations</small>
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
              {session.title || "New conversation"}
            </span>
          </button>
        ))}
      </div>

      <div className="sidebar-footer">
        Local AI workspace
      </div>

    </aside>
  );
}

