import { AccountControl } from "../components/AuthGate";
import { Menu, Sun, Moon, Pencil, Trash2, X } from "lucide-react";
import Sidebar from "../components/Sidebar";

export default function MainLayout({ ui, children }) {
  return (
    <div className={"app " + (ui.menuOpen ? "menu-open" : "")}>

      <Sidebar showLearning={!ui.cloud||ui.learningOwner!==false} open={ui.menuOpen} close={()=>ui.setMenuOpen(false)}
        sessions={ui.sessions}
        active={ui.active}
        busy={ui.busy}
        newChat={ui.newChat}
        openChat={ui.openChat}
        refresh={ui.refresh}
      />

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

          <div className="header-title">
            <small>Workspace</small>
            <h2>{ui.pageTitle}</h2>
          </div>

          <div className="header-actions"><AccountControl />

            <div className="connection">
              <span className={ui.online ? "online" : ""} />
              {ui.online === null
                ? "Checking backend"
                : ui.online
                  ? "Backend online"
                  : "Backend offline"}
            </div>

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

        {ui.cloud&&<div className="cloud-original-notice">Cloud preview · Use sample documents only. AI answers are drafts.</div>}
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

