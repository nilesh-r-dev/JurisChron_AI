import { Check } from "lucide-react";
import { useTheme, THEMES } from "../hooks/useTheme";

export default function ThemePicker() {

  const { theme, setTheme } = useTheme();

  return (

    <div className="theme-picker">

      {THEMES.map(item => (

        <button

          key={item.id}

          type="button"

          className={
            "theme-card " +
            (theme === item.id ? "theme-selected" : "")
          }

          aria-pressed={theme === item.id}

          onClick={() => setTheme(item.id)}

        >

          <div
            className="theme-preview"
            style={{ background: item.bg }}
          >

            <div
              className="theme-preview-side"
              style={{ background: item.accent }}
            />

            <div className="theme-preview-main">

              <span
                className="theme-preview-message"
                style={{ background: item.panel }}
              />

              <span
                className="theme-preview-input"
                style={{ background: item.panel }}
              />

            </div>

          </div>

          <div className="theme-name">

            {item.name}

            {theme === item.id && <Check size={16} />}

          </div>

        </button>

      ))}

    </div>

  );
}
