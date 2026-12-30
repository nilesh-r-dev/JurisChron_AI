import { t, useLanguage } from "../i18n/language.jsx";
import { Check } from "lucide-react";
import { useId } from "react";
import { useTheme, THEMES } from "../hooks/useTheme";

export default function ThemePicker() {
  useLanguage();
  const { theme, setTheme } = useTheme();
  const name = useId();

  return (
    <fieldset className="jc-theme-list" aria-label={t("App theme")}>
      {THEMES.map(item => (
        <label key={item.id} className="jc-theme-option">
          <input
            type="radio"
            name={name}
            value={item.id}
            checked={theme === item.id}
            onChange={() => setTheme(item.id)}
          />
          <span className="jc-theme-swatch" style={{ background: item.bg, borderColor: item.accent }} aria-hidden="true">
            <span style={{ background: item.accent }} />
            <span style={{ background: item.panel }} />
          </span>
          <span className="jc-settings-copy">
            <strong>{t(item.name)}</strong>
            <small>{item.dark ? t("Dark theme") : t("Light theme")}</small>
          </span>
          <span className="jc-theme-check" aria-hidden="true">
            {theme === item.id && <Check size={16} />}
          </span>
        </label>
      ))}
    </fieldset>
  );
}
