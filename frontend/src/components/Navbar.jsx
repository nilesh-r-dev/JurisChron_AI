import { Menu, Sun, Moon, Pencil, Trash2 } from "lucide-react";

export default function Navbar({ ui }) {
  return (
    <header className="header">

      <button
        className="icon-button mobile-menu"
        aria-label="Toggle sidebar"
        onClick={() => ui.setMenuOpen(!ui.menuOpen)}
      >
        <Menu size={22} />
      </button>

      <div className="header-title">
        <small>Workspace</small>
        <h2>{ui.pageTitle || "JurisChron AI"}</h2>
      </div>

      <div className="header-actions">

        <div className="connection">
          <span className={ui.online ? "online" : ""} />

          {ui.online === null
            ? "Checking backend"
            : ui.online
              ? "Backend online"
              : "Backend offline"}
        </div>

        {ui.active && ui.chatPage && (
          <>
            <button
              className="icon-button"
              disabled={ui.busy}
              title="Rename conversation"
              onClick={ui.rename}
            >
              <Pencil size={17} />
            </button>

            <button
              className="icon-button"
              disabled={ui.busy}
              title="Delete conversation"
              onClick={ui.remove}
            >
              <Trash2 size={17} />
            </button>
          </>
        )}

        <button
          className="icon-button"
          title="Change theme"
          onClick={ui.toggleTheme}
        >
          {ui.dark ? <Sun size={19} /> : <Moon size={19} />}
        </button>

      </div>

    </header>
  );
}