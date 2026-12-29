import { ArrowRight, ArrowUpRight, BookOpen, FileText, FolderOpen, Scale, ShieldCheck } from 'lucide-react'
import BrandLogo from '../src/components/BrandLogo'
import './RoyalEntrance.css'

export function EntranceBrand({ onHome }) {
  const content = <><BrandLogo/><span><strong>JurisChron <em>AI</em></strong><small>Legal intelligence</small></span></>
  return onHome
    ? <button type="button" onClick={onHome} className="jc-entrance-brand" aria-label="JurisChron AI home">{content}</button>
    : <div className="jc-entrance-brand">{content}</div>
}

const features = [
  { icon: BookOpen, title: 'Legal research', detail: 'Find relevant Indian statutes, articles and judgments with source references.' },
  { icon: FolderOpen, title: 'Case intelligence', detail: 'Organize documents, review evidence and understand the chronology of a case.' },
  { icon: FileText, title: 'Document analysis', detail: 'Extract text from legal files, explore summaries and create structured reports.' },
]

export default function PublicLanding({ onSignIn, onRegister }) {
  return <div className="jc-entrance">
    <header className="jc-entrance-header">
      <div className="jc-entrance-header-inner">
        <EntranceBrand />
        <nav className="jc-entrance-nav" aria-label="Public navigation">
          <a href="#overview">Overview</a>
          <a href="#capabilities">Capabilities</a>
        </nav>
        <div className="jc-entrance-actions">
          <button type="button" className="jc-entrance-signin" onClick={onSignIn}>Sign in</button>
          <button type="button" className="jc-entrance-gold jc-entrance-header-cta" onClick={onRegister}>Create account <ArrowUpRight size={16} aria-hidden="true"/></button>
        </div>
      </div>
    </header>
    <main>
      <section className="jc-entrance-hero" id="overview" aria-labelledby="jc-entrance-title">
        <div className="jc-entrance-art" aria-hidden="true"/>
        <div className="jc-entrance-shade" aria-hidden="true"/>
        <div className="jc-entrance-hero-inner">
          <div className="jc-entrance-copy">
            <div className="jc-entrance-kicker"><span aria-hidden="true"/> Your intelligent legal workspace</div>
            <h1 id="jc-entrance-title">Find clarity.<br/>Build a <em>stronger case.</em></h1>
            <p>Research Indian law, understand complex documents and organize the evidence that matters — all in one intelligent workspace.</p>
            <div className="jc-entrance-cta-row">
              <button type="button" className="jc-entrance-gold" onClick={onSignIn}>Open your workspace <ArrowRight size={18} aria-hidden="true"/></button>
              <a className="jc-entrance-outline" href="#capabilities">Explore capabilities <ArrowUpRight size={16} aria-hidden="true"/></a>
            </div>
            <div className="jc-entrance-privacy"><ShieldCheck size={16} aria-hidden="true"/> Your account. Your case files.</div>
          </div>
        </div>
        <div className="jc-entrance-hero-line" aria-hidden="true"/>
      </section>
      <section className="jc-entrance-features" id="capabilities" aria-labelledby="jc-capabilities-title">
        <div className="jc-entrance-features-heading">
          <h2 id="jc-capabilities-title">From documents to understanding.</h2>
          <p>Tools for legal research and case preparation, in a single workspace.</p>
        </div>
        <div className="jc-entrance-feature-grid">
          {features.map(({icon: Icon, title, detail}) => <article className="jc-entrance-feature" key={title}>
            <div className="jc-entrance-feature-icon"><Icon size={23} strokeWidth={1.6} aria-hidden="true"/></div>
            <div><h3>{title}</h3><p>{detail}</p></div>
          </article>)}
        </div>
      </section>
    </main>
    <footer className="jc-entrance-footer">
      <span><Scale size={16} aria-hidden="true"/> JurisChron AI</span>
      <span>Legal research and case intelligence</span>
      <button type="button" onClick={onSignIn}>Sign in <ArrowRight size={15} aria-hidden="true"/></button>
    </footer>
  </div>
}
