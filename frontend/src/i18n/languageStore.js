import translations from './translations.json' with { type: 'json' };

export const LANGUAGE_KEY = 'jurischron.interface.language.v1';
export const LANGUAGES = Object.freeze([
  { id: 'en', name: 'English', locale: 'en-IN' },
  { id: 'mr', name: 'मराठी', locale: 'mr-IN' },
  { id: 'hi', name: 'हिन्दी', locale: 'hi-IN' },
]);
export const normalLanguage = value => LANGUAGES.some(l => l.id === value) ? value : 'en';
export function readLanguage(storage) {
  try { return normalLanguage(storage?.getItem(LANGUAGE_KEY)); }
  catch { return 'en'; }
}
let current = 'en';
try { current = readLanguage(globalThis.localStorage); } catch {}
const listeners = new Set();
export const getLanguage = () => current;
export function subscribeLanguage(callback) {
  listeners.add(callback);
  return () => listeners.delete(callback);
}
function applyLanguage(next) {
  current = normalLanguage(next);
  if (typeof document !== 'undefined') document.documentElement.lang = current;
  for (const notify of listeners) notify();
}
export function setLanguage(next) {
  if (!LANGUAGES.some(l => l.id === next)) return;
  try { globalThis.localStorage?.setItem(LANGUAGE_KEY, next); } catch {}
  if (next !== current) applyLanguage(next);
}
if (typeof window !== 'undefined') {
  applyLanguage(current);
  window.addEventListener('storage', event => {
    if (event.key === LANGUAGE_KEY || event.key === null) {
      try { applyLanguage(readLanguage(window.localStorage)); } catch {}
    }
  });
}
// Only use for UI-owned labels/messages, not source texts, chat answers,
// user-entered titles, filenames, API values, identifiers or legal records.
export function translate(value, language = current) {
  if (typeof value !== 'string' || language === 'en' || !value.trim()) return value;
  const index = language === 'mr' ? 0 : language === 'hi' ? 1 : -1;
  if (index < 0) return value;
  const key = value.trim().replace(/\s+/g, ' ');
  if (!Object.hasOwn(translations, key)) return value;
  return value.match(/^\s*/)[0] + translations[key][index] + value.match(/\s*$/)[0];
}
export const t = value => translate(value);
export function uiMessage(value) {
  if (typeof value !== 'string') return value;
  const exact = t(value);
  if (exact !== value || current === 'en') return exact;
  // Only translate known interface-generated structures. Preserve filenames,
  // user details, backend evidence and any unknown text verbatim.
  if (value.includes(' | ')) return value.split(' | ').map(t).join(' | ');
  const upload = /^Uploading and indexing (\d+) document\(s\)\.\.\.$/.exec(value);
  if (upload) return current==='mr' ? upload[1]+' कागदपत्रे अपलोड आणि अनुक्रमित करत आहे…' : upload[1]+' दस्तावेज़ अपलोड और इंडेक्स हो रहे हैं…';
  const sent = /^(\d+) of (\d+) files uploaded\.(.*)$/.exec(value);
  if (sent) return current==='mr' ? sent[2]+' पैकी '+sent[1]+' फाइल अपलोड झाल्या.'+sent[3] : sent[2]+' में से '+sent[1]+' फ़ाइलें अपलोड हुईं।'+sent[3];
  return value;
}
