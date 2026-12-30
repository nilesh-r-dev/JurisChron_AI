import { useId, useSyncExternalStore } from 'react';
import { Globe } from 'lucide-react';
import { LANGUAGES, getLanguage, subscribeLanguage, setLanguage, t } from './languageStore.js';
import './LanguageSelector.css';
export { t, uiMessage } from './languageStore.js';
export function useLanguage() {
  return useSyncExternalStore(subscribeLanguage, getLanguage, getLanguage);
}
// Native select supports keyboard, screen readers and mobile OS controls.
export function LanguageSelector() {
  const language = useLanguage();
  return <label className="jc-interface-language" title={t('Interface language')}>
    <Globe size={17} aria-hidden="true"/>
    <select aria-label={t('Interface language')} value={language} onChange={event=>setLanguage(event.target.value)}>
      {LANGUAGES.map(item=><option key={item.id} value={item.id} lang={item.id}>{item.name}</option>)}
    </select>
  </label>;
}
export function LanguageSettings() {
  const language=useLanguage(),name=useId();
  return <section className="dashboard-panel jc-settings-panel">
    <h2>{t('Interface language')}</h2>
    <fieldset className="jc-language-list" aria-label={t('Choose your preferred language')}>
      {LANGUAGES.map(item=><label key={item.id} className="jc-language-option">
        <input type="radio" name={name} value={item.id} checked={language===item.id} onChange={()=>setLanguage(item.id)}/>
        <span lang={item.id}>{item.name}</span>
      </label>)}
    </fieldset>
    <small>{t('Your interface language is saved in this browser.')}</small>
  </section>;
}
