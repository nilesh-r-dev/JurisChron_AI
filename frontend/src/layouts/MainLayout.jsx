import { AccountControl } from "../components/AuthGate";
import { Menu, Sun, Moon, Pencil, Trash2, X, PanelLeft } from "lucide-react";
import Sidebar from "../components/Sidebar";
import { WorkspaceLayout, useWorkspaceLayout, ResizeHandle } from "./WorkspaceLayout";

export default function MainLayout(props) {
  return <WorkspaceLayout><ResizableMainLayout {...props}/></WorkspaceLayout>;
}

function ResizableMainLayout({ ui, children }) {
  const {preferences, effective, change, toggleSidebar} = useWorkspaceLayout();
  const style = {
    "--jc-sidebar-width": effective.sidebarWidth + "px",
    "--jc-nav-max": (preferences.navHeight === null ? effective.navDefaultMax : effective.navMax) + "px",
    "--jc-nav-height": preferences.navHeight === null ? "auto" : effective.navHeight + "px",
    "--jc-chat-width": effective.chatWidth + "px",
    "--jc-composer-height": effective.composerHeight + "px",
    "--jc-page-width": preferences.pageWidth + "px",
    "--jc-message-font": preferences.messageFont + "px",
  };
  return (
    <div className={"app jc-resizable-layout " + (ui.menuOpen ? "menu-open " : "") + (preferences.sidebarHidden ? "jc-sidebar-hidden" : "")} style={style}>

      <Sidebar showLearning={!ui.cloud||ui.learningOwner===true} open={ui.menuOpen} close={()=>ui.setMenuOpen(false)}
        sessions={ui.sessions}
        active={ui.active}
        busy={ui.busy}
        newChat={ui.newChat}
        openChat={ui.openChat}
        refresh={ui.refresh}
      />

      <ResizeHandle className="jc-sidebar-splitter" label="Resize sidebar" controls="jc-workspace-sidebar"
        value={effective.sidebarWidth} min={180} max={effective.sidebarMax}
        onChange={value => change("sidebarWidth", value)}
        onReset={() => change("sidebarWidth", 266)}/>

      {ui.menuOpen && (
        <button
          className="backdrop"
          aria-label="Close menu"
          onClick={() => ui.setMenuOpen(false)}
        />
      )}

      <main className="main">

        <header className="header">

          <button
            className="icon-button mobile-menu"
            onClick={() => ui.setMenuOpen(!ui.menuOpen)}
            aria-label="Toggle menu"
          >
            <Menu size={22} />
          </button>

          <button type="button" className="icon-button jc-sidebar-toggle"
            title={preferences.sidebarHidden ? "Show sidebar" : "Hide sidebar"}
            aria-label={preferences.sidebarHidden ? "Show sidebar" : "Hide sidebar"}
            aria-controls="jc-workspace-sidebar" aria-expanded={!preferences.sidebarHidden} onClick={toggleSidebar}>
            <PanelLeft size={20}/>
          </button>

          <div className="header-title">
            <small>Workspace</small>
            <h2>{ui.pageTitle}</h2>
          </div>

          <div className="header-actions"><AccountControl />

            {!ui.cloud&&<div className="connection">
              <span className={ui.online ? "online" : ""} />
              {ui.online === null
                ? "Checking backend"
                : ui.online
                  ? "Backend online"
                  : "Backend offline"}
            </div>}

            {ui.chatPage && ui.active && (
              <>
                <button
                  className="icon-button"
                  disabled={ui.busy}
                  onClick={ui.rename}
                  title="Rename conversation"
                >
                  <Pencil size={17} />
                </button>

                <button
                  className="icon-button"
                  disabled={ui.busy}
                  onClick={ui.remove}
                  title="Delete conversation"
                >
                  <Trash2 size={17} />
                </button>
              </>
            )}

            <button
              className="icon-button"
              onClick={ui.toggleTheme}
              title="Change theme"
            >
              {ui.dark ? <Sun size={19} /> : <Moon size={19} />}
            </button>

          </div>

        </header>

        {ui.error && (
          <div className="error" role="alert">
            <span>{ui.error}</span>
            <button onClick={ui.clearError} aria-label="Dismiss error">
              <X size={17} />
            </button>
          </div>
        )}

        {children}

      </main>
    </div>
  );
}

