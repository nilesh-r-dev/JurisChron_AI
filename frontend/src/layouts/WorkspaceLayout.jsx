import { t, useLanguage } from "../i18n/language.jsx";
import { createContext, useContext, useEffect, useMemo, useRef, useState } from "react";
import { DEFAULT_LAYOUT, LAYOUT_KEY, LAYOUT_LIMITS, clamp, effectiveLayout, normalizeLayout } from "./layoutPreferences";
import "./WorkspaceLayout.css";

const LayoutContext = createContext(null);
function loadLayout() {
  try { return normalizeLayout(JSON.parse(localStorage.getItem(LAYOUT_KEY))); }
  catch { return {...DEFAULT_LAYOUT}; }
}
function viewport() {
  return typeof window === "undefined" ? {width: 1440, height: 900} : {width: window.innerWidth, height: window.innerHeight};
}

export function WorkspaceLayout({ children }) {
  useLanguage();
  const [preferences, setPreferences] = useState(loadLayout);
  const [size, setSize] = useState(viewport);
  useEffect(() => {
    const resize = () => setSize(viewport());
    window.addEventListener("resize", resize);
    return () => window.removeEventListener("resize", resize);
  }, []);
  useEffect(() => {
    try { localStorage.setItem(LAYOUT_KEY, JSON.stringify(preferences)); } catch {}
  }, [preferences]);
  const effective = useMemo(() => effectiveLayout(preferences, size.width, size.height), [preferences, size]);
  const value = {
    preferences, effective,
    change: (key, next) => setPreferences(current => normalizeLayout({...current, [key]: next})),
    toggleSidebar: () => setPreferences(current => ({...current, sidebarHidden: !current.sidebarHidden})),
    reset: () => setPreferences({...DEFAULT_LAYOUT}),
  };
  return <LayoutContext.Provider value={value}>{children}</LayoutContext.Provider>;
}
export function useWorkspaceLayout() {
  const layout = useContext(LayoutContext);
  if (!layout) throw new Error("Workspace layout provider is missing");
  return layout;
}

// A pointer-captured, keyboard-accessible splitter. Start from the rendered
// dimension rather than a stored preference when the window is smaller.
export function ResizeHandle({ label, orientation = "vertical", className = "", value, min, max, onChange, getStartValue, scale = 1, onReset, controls }) {
  useLanguage();
  const drag = useRef(null);
  const coordinate = event => orientation === "vertical" ? event.clientX : event.clientY;
  function finish(event) {
    if (drag.current?.id !== event.pointerId) return;
    drag.current = null;
    event.currentTarget.removeAttribute("data-dragging");
    if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
  }
  return <div
    className={"jc-resize-handle " + className}
    role="separator"
    aria-label={t(label)}
    aria-controls={controls}
    aria-orientation={orientation}
    aria-valuemin={min}
    aria-valuemax={max}
    aria-valuenow={clamp(value, min, max)}
    aria-valuetext={clamp(value, min, max) + " " + t("pixels")}
    tabIndex={0}
    title={t(label) + " " + t("(drag or use arrow keys; double-click to reset)")}
    onPointerDown={event => {
      if (!event.isPrimary || event.button !== 0 || drag.current) return;
      event.preventDefault();
      event.currentTarget.focus({preventScroll: true});
      event.currentTarget.setPointerCapture(event.pointerId);
      drag.current = {id: event.pointerId, start: coordinate(event), value: getStartValue?.() ?? value};
      event.currentTarget.setAttribute("data-dragging", "");
    }}
    onPointerMove={event => {
      const start = drag.current;
      if (!start || start.id !== event.pointerId) return;
      onChange(clamp(start.value + (coordinate(event) - start.start) * scale, min, max));
    }}
    onPointerUp={finish}
    onPointerCancel={finish}
    onLostPointerCapture={event => {
      if (drag.current?.id === event.pointerId) drag.current = null;
      event.currentTarget.removeAttribute("data-dragging");
    }}
    onDoubleClick={() => onReset?.()}
    onKeyDown={event => {
      const start = getStartValue?.() ?? value;
      const positive = orientation === "vertical" ? "ArrowRight" : "ArrowDown";
      const negative = orientation === "vertical" ? "ArrowLeft" : "ArrowUp";
      const delta = event.shiftKey ? 25 : 10;
      let next;
      if (event.key === positive) next = start + delta * Math.sign(scale);
      else if (event.key === negative) next = start - delta * Math.sign(scale);
      else if (event.key === "Home") next = min;
      else if (event.key === "End") next = max;
      else return;
      event.preventDefault();
      onChange(clamp(next, min, max));
    }}
  ><span aria-hidden="true" /></div>;
}

const fields = [
  ["sidebarWidth", "Sidebar width", "px"],
  ["navHeight", "Navigation height", "px"],
  ["chatWidth", "Chat width", "px"],
  ["composerHeight", "Message input height", "px"],
  ["pageWidth", "Workspace page width", "px"],
  ["messageFont", "Chat text size", "px"],
];
export function LayoutSettings() {
  useLanguage();
  const {preferences, effective, change, reset} = useWorkspaceLayout();
  return <div className="dashboard-panel jc-settings-panel">
    <div className="jc-layout-settings-heading">
      <h2>{t("Workspace layout")}</h2>
      <button type="button" className="outline" onClick={reset}>{t("Reset layout")}</button>
    </div>
    <div className="jc-layout-settings-fields">
      {fields.map(([key, label, unit]) => {
        const [min,max] = LAYOUT_LIMITS[key];
        const value = preferences[key] ?? effective.navHeight;
        return <label key={key} className="jc-layout-setting">
          <span>{t(label)}<output>{value} {unit}</output></span>
          <input type="range" min={min} max={max} step={1} value={value} onChange={e => change(key, Number(e.target.value))}/>
        </label>;
      })}
      <label className="jc-layout-setting jc-layout-check">
        <input type="checkbox" checked={preferences.sidebarHidden} onChange={e => change("sidebarHidden", e.target.checked)}/>{t("Hide sidebar on desktop")}</label>
    </div>
    <small>{t("Drag the panel edges or adjust these controls. Sizes are saved in this browser.")}</small>
  </div>;
}
