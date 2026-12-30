import { t, useLanguage, LanguageSelector } from "../src/i18n/language.jsx";
import { ArrowRight, ArrowUpRight, BookOpen, FileText, FolderOpen, Scale, ShieldCheck } from 'lucide-react'
import BrandLogo from '../src/components/BrandLogo'
import './RoyalEntrance.css'

export function EntranceBrand({ onHome }) {
  useLanguage();
  const content = <><BrandLogo/><span><strong>JurisChron <em>AI</em></strong><small>{t("Legal intelligence")}</small></span></>
  return onHome
    ? <button type="button" onClick={onHome} className="jc-entrance-brand" aria-label={t("JurisChron AI home")}>{content}</button>
    : <div className="jc-entrance-brand">{content}</div>
}

const features = [
  { icon: BookOpen, title: 'Legal research', detail: 'Find relevant Indian statutes, articles and judgments with source references.' },
  { icon: FolderOpen, title: 'Case intelligence', detail: 'Organize documents, review evidence and understand the chronology of a case.' },
  { icon: FileText, title: 'Document analysis', detail: 'Extract text from legal files, explore summaries and create structured reports.' },
]

export default function PublicLanding({ onSignIn, onRegister }) {
  useLanguage();
  return <div className="jc-entrance">
    <header className="jc-entrance-header">
      <div className="jc-entrance-header-inner">
        <EntranceBrand />
        <nav className="jc-entrance-nav" aria-label={t("Public navigation")}>
          <a href="#overview">{t("Overview")}</a>
          <a href="#capabilities">{t("Capabilities")}</a>
        </nav>
        <div className="jc-entrance-actions"><LanguageSelector/>
          <button type="button" className="jc-entrance-signin" onClick={onSignIn}>{t("Sign in")}</button>
          <button type="button" className="jc-entrance-gold jc-entrance-header-cta" onClick={onRegister}>{t("Create account")+" "}<ArrowUpRight size={16} aria-hidden="true"/></button>
        </div>
      </div>
    </header>
    <main>
      <section className="jc-entrance-hero" id="overview" aria-labelledby="jc-entrance-title">
        <div className="jc-entrance-art" aria-hidden="true"/>
        <div className="jc-entrance-shade" aria-hidden="true"/>
        <div className="jc-entrance-hero-inner">
          <div className="jc-entrance-copy">
            <div className="jc-entrance-kicker"><span aria-hidden="true"/>{" "+t("Your intelligent legal workspace")}</div>
            <h1 id="jc-entrance-title">{t("Find clarity.")}<br/><em>{t("Build a stronger case.")}</em></h1>
            <p>{t("Research Indian law, understand complex documents and organize the evidence that matters — all in one intelligent workspace.")}</p>
            <div className="jc-entrance-cta-row">
              <button type="button" className="jc-entrance-gold" onClick={onSignIn}>{t("Open your workspace")+" "}<ArrowRight size={18} aria-hidden="true"/></button>
              <a className="jc-entrance-outline" href="#capabilities">{t("Explore capabilities")+" "}<ArrowUpRight size={16} aria-hidden="true"/></a>
            </div>
            <div className="jc-entrance-privacy"><ShieldCheck size={16} aria-hidden="true"/>{" "+t("Your account. Your case files.")}</div>
          </div>
        </div>
        <div className="jc-entrance-hero-line" aria-hidden="true"/>
      </section>
      <section className="jc-entrance-features" id="capabilities" aria-labelledby="jc-capabilities-title">
        <div className="jc-entrance-features-heading">
          <h2 id="jc-capabilities-title">{t("From documents to understanding.")}</h2>
          <p>{t("Tools for legal research and case preparation, in a single workspace.")}</p>
        </div>
        <div className="jc-entrance-feature-grid">
          {features.map(({icon: Icon, title, detail}) => <article className="jc-entrance-feature" key={title}>
            <div className="jc-entrance-feature-icon"><Icon size={23} strokeWidth={1.6} aria-hidden="true"/></div>
            <div><h3>{t(title)}</h3><p>{t(detail)}</p></div>
          </article>)}
        </div>
      </section>
    </main>
    <footer className="jc-entrance-footer">
      <span><Scale size={16} aria-hidden="true"/> JurisChron AI</span>
      <span>{t("Legal research and case intelligence")}</span>
      <button type="button" onClick={onSignIn}>{t("Sign in")+" "}<ArrowRight size={15} aria-hidden="true"/></button>
    </footer>
  </div>
}
