export const LAYOUT_KEY = "jc-workspace-layout-v2";
export const DEFAULT_LAYOUT = Object.freeze({
  sidebarWidth: 266,
  sidebarHidden: false,
  navHeight: null,
  chatWidth: 850,
  composerHeight: 65,
  pageWidth: 1300,
  messageFont: 16,
});
export const LAYOUT_LIMITS = Object.freeze({
  sidebarWidth: [180, 480],
  navHeight: [80, 620],
  chatWidth: [320, 1800],
  composerHeight: [45, 280],
  pageWidth: [760, 2400],
  messageFont: [13, 22],
});
export function clamp(value, min, max) {
  return Math.round(Math.max(min, Math.min(Math.max(min, max), value)));
}
export function normalizeLayout(raw) {
  const result = {...DEFAULT_LAYOUT};
  if (!raw || typeof raw !== "object") return result;
  for (const [key, [min, max]] of Object.entries(LAYOUT_LIMITS)) {
    if (typeof raw[key] === "number" && Number.isFinite(raw[key])) {
      result[key] = clamp(raw[key], min, max);
    }
  }
  result.sidebarHidden = raw.sidebarHidden === true;
  return result;
}
export function effectiveLayout(preferences, width, height) {
  const mobile = width <= 760;
  const sidebarMax = Math.max(180, Math.min(480, width - 500));
  const sidebarWidth = clamp(preferences.sidebarWidth, 180, sidebarMax);
  const mainWidth = width - (mobile || preferences.sidebarHidden ? 0 : sidebarWidth);
  const chatMax = Math.max(320, Math.min(1800, mainWidth - 50));
  const navMax = Math.max(80, Math.min(620, height - 280));
  const composerMax = Math.max(45, Math.min(280, Math.floor(height * .38)));
  return {
    mobile, sidebarWidth, sidebarMax, mainWidth, chatMax, navMax, composerMax,
    navDefaultMax: Math.min(navMax, height * .46),
    chatWidth: clamp(preferences.chatWidth, 320, chatMax),
    navHeight: clamp(preferences.navHeight ?? Math.min(355, height * .46), 80, navMax),
    composerHeight: clamp(preferences.composerHeight, 45, composerMax),
  };
}
