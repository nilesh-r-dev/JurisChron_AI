import { t, uiMessage, useLanguage, LanguageSelector } from "../src/i18n/language.jsx";
import { Component, lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react'
import { Scale, ShieldCheck, LockKeyhole, ArrowRight, Mail, Eye, EyeOff, ArrowLeft, UserRound, CheckCircle2, FolderLock, FolderOpen, FileText, Download, Plus, LogOut, RefreshCw, Upload, LibraryBig, MessageSquare, BookOpen, Settings, Menu, X, Search, BookOpenCheck } from 'lucide-react'
import CloudChat from './CloudChat.jsx'
import PublicLanding, { EntranceBrand } from './PublicLanding.jsx'
import { initialEntranceView, showPublicEntrance, canShowEarlyEntrance, hasStoredSession } from './entranceState.js'
const loadWorkspace = () => import('./OriginalContext.jsx')
const OriginalWorkspace = lazy(loadWorkspace)
import { cloudClient, currentSession, verifiedProfile, request, idPath, validateFile, authError, startGoogleSignIn, normalizeEmail, sendRecovery, verifyRecoveryCode, resendSignupCode, verifySignupCode, setAccountPassword, MIN_PASSWORD_LENGTH, validateNewPassword } from './client.js'

const roles = [['student','Student'],['lawyer','Lawyer / Advocate'],['researcher','Legal researcher'],['other','Other']]
const callback = new URL(location.href)
const recoveryRequested = callback.searchParams.get('jc_auth') === 'reset'
const pendingRecovery = callback.searchParams.get('jc_auth') === 'recover'
const pendingSignup = callback.searchParams.get('jc_auth') === 'verify'
const RECOVERY_KEY = 'jc-cloud-recovery-user'
function recoveryUser() { try { return sessionStorage.getItem(RECOVERY_KEY) } catch { return null } }
function rememberRecovery(uid) { try { if(uid)sessionStorage.setItem(RECOVERY_KEY,uid);else sessionStorage.removeItem(RECOVERY_KEY) } catch {} }
const callbackRequested = callback.searchParams.has('code') || callback.searchParams.has('error') || callback.searchParams.has('error_code') || callback.hash.includes('error=')
const callbackFailed = callback.searchParams.has('error') || callback.searchParams.has('error_code') || callback.hash.includes('error=')
function stripCallback() { history.replaceState(null, '', location.pathname) }
function Heading({title,subtitle,icon:Icon=LockKeyhole}) {
  useLanguage();
  return <><div className="jc-auth-symbol"><Icon size={25}/></div><h2>{t(title)}</h2><p className="jc-auth-sub">{uiMessage(subtitle)}</p></>
}
function Shell({children,onHome}) {
  useLanguage();
  return <div className="jc-auth-screen jc-royal-auth">
    <aside className="jc-auth-brand">
      <div className="jc-auth-brand-header">
        <EntranceBrand onHome={onHome}/>
        {onHome&&<button type="button" onClick={onHome} className="jc-auth-home"><ArrowLeft size={15}/>{" "+t("Home")}</button>}
      </div>
      <div className="jc-auth-hero">
        <div className="jc-entrance-kicker"><span aria-hidden="true"/>{" "+t("Your intelligent legal workspace")}</div>
        <h1>{t("A clearer view of every case.")}</h1>
        <p>{t("Bring your research, documents and case intelligence together in a workspace designed for the way you work.")}</p>
        <div className="jc-trust-row"><span><ShieldCheck size={17}/>{t("Verified email")}</span><span><FolderLock size={17}/>{t("Private case files")}</span></div>
      </div>
    </aside>
    <main className="jc-auth-main"><section className="jc-auth-card"><div className="jc-auth-card-inner"><div className="jc-auth-language-row"><LanguageSelector/></div>{children}</div></section></main>
  </div>
}
function Password({value,setValue,label='Password',fresh=false}) {
  useLanguage();
  const [shown,setShown]=useState(false)
  return <label className="jc-field"><span>{t(label)}</span><span className="jc-input-wrap"><LockKeyhole size={17}/><input autoComplete={fresh?'new-password':'current-password'} required type={shown?'text':'password'} minLength={fresh?MIN_PASSWORD_LENGTH:1} maxLength={72} value={value} onChange={e=>setValue(e.target.value)} placeholder={fresh?t("At least 8 characters"):t("Enter your password")}/><button type="button" className="jc-eye" aria-label={shown?t("Hide password"):t("Show password")} onClick={()=>setShown(s=>!s)}>{shown?<EyeOff size={17}/>:<Eye size={17}/>}</button></span></label>
}
function Email({email,setEmail}) {
  useLanguage();
  return <label className="jc-field"><span>{t("Email address")}</span><span className="jc-input-wrap"><Mail size={17}/><input type="email" required maxLength={254} autoComplete="email" value={email} onChange={e=>setEmail(e.target.value)} placeholder="you@example.com"/></span></label>
}
function Action({children,disabled=false}) {
  useLanguage();return <button className="jc-auth-button jc-primary" disabled={disabled} type="submit">{children}<ArrowRight size={18}/></button>}
function Notice({error,message}) {
  useLanguage();return <>{error&&<p role="alert" className="jc-auth-error">{uiMessage(error)}</p>}{message&&<p role="status" className="jc-auth-success"><CheckCircle2 size={17}/>{uiMessage(message)}</p>}</>}
export function Login({client,session,recovery,callbackError,callbackMessage,leaveRecovery,initialMode,onHome}) {
  useLanguage();
  const [mode,setMode]=useState(recovery?'reset':(pendingRecovery||(recoveryRequested&&callbackError))?'recoveryCode':pendingSignup?'signupCode':initialMode==='register'?'register':'login'),[email,setEmail]=useState(''),[pass,setPass]=useState(''),[confirm,setConfirm]=useState(''),[code,setCode]=useState('')
  const [busy,setBusy]=useState(false),[error,setError]=useState(callbackError||''),[message,setMessage]=useState(callbackMessage||'')
  const lock=useRef(false)
  function go(v){setMode(v);setPass('');setConfirm('');setCode('');setMessage('');setError('')}
  async function submit(e){
    e.preventDefault();if(lock.current)return;lock.current=true;setBusy(true);setMessage('');setError('')
    try{
      if(mode==='login'){
        const {error}=await client.auth.signInWithPassword({email:normalizeEmail(email),password:pass})
        if(error?.code==='email_not_confirmed'){go('signupCode');setMessage('Your email is not verified yet. Enter the code in your signup email, or request a new code. Your password does not need to be changed.');return}
        if(error)throw new Error(authError(error))
        setPass('')
      }else if(mode==='register'){
        validateNewPassword(pass,confirm)
        const {data,error}=await client.auth.signUp({email:normalizeEmail(email),password:pass,options:{emailRedirectTo:location.origin+'/'}})
        if(error)throw new Error(authError(error))
        // An immediate session is a configuration fault, not verified registration.
        if(data.session){await client.auth.signOut({scope:'local'});throw new Error('Email confirmation is not enforced. Registration is paused.')}
        go('signupCode');setMessage('If this address can register, a verification email has been sent. Enter the newest signup verification code below.')
      }else if(mode==='forgot'){
        await sendRecovery(client,email,location.origin)
        go('recoveryCode');setMessage('If this account can receive email, a recovery message was sent. Enter the newest password-reset code for this exact email address.')
      }else if(mode==='recoveryCode'){
        await verifyRecoveryCode(client,email,code)
        setCode('')
      }else if(mode==='signupCode'){
        await verifySignupCode(client,email,code)
        setCode('')
      }else if(mode==='reset'){
        if(!recovery||!session)throw new Error('Request a new password reset link first.')
        await setAccountPassword(client,session.user.id,pass,confirm)
        const out=await client.auth.signOut({scope:'local'})
        if(out.error)throw new Error('Password updated. Sign out and sign in again to continue.')
        leaveRecovery('Password updated. Sign in using your new password.')
      }
    }catch(e){setError(e.message)}finally{setBusy(false);lock.current=false}
  }
  async function resend(){
    if(lock.current)return;lock.current=true;setBusy(true);setError('');setMessage('');setCode('')
    try{
      if(mode==='signupCode')await resendSignupCode(client,email,location.origin)
      else if(mode==='recoveryCode')await sendRecovery(client,email,location.origin)
      else throw new Error('Choose a verification screen first.')
      setMessage('If the account can receive this email, a new code has been sent. Use only the newest code for this email address. Older codes may no longer work.')
    }catch(e){setError(e.message)}finally{setBusy(false);lock.current=false}
  }
  async function google(){
    if(lock.current)return;lock.current=true;setBusy(true);setMessage('');setError('')
    try{await startGoogleSignIn(client,location.origin)}catch(e){setError(e.message);setBusy(false);lock.current=false}
  }
  const reset=mode==='reset', register=mode==='register', forgot=mode==='forgot', recoveryCode=mode==='recoveryCode', signupCode=mode==='signupCode', isCode=recoveryCode||signupCode
  const title=reset?'Create new password':register?'Create your account':forgot?'Forgot password?':recoveryCode?'Verify recovery code':signupCode?'Verify your email':'Welcome back'
  return <Shell onHome={!busy&&(mode==='login'||mode==='register')?onHome:undefined}><Heading title={title} subtitle={reset?t("Choose a new password for your verified account."):register?t("Register an email address to begin."):forgot?t("Receive a secure password-reset code."):recoveryCode?t("Enter the newest code from your password-reset email."):signupCode?t("Enter the newest signup verification code to activate your account."):t("Sign in to your legal workspace.")}/>
    {(mode==='login'||register)&&<><button className="jc-auth-button jc-google" type="button" disabled={busy} onClick={google}><span className="jc-google-mark" aria-hidden="true">G</span>{t("Continue with Google")}<ArrowRight size={18}/></button><div className="jc-divider"><span/>{t("or use email")}<span/></div></>}
    <form className="jc-auth-form" onSubmit={submit}>
      {!reset&&<Email email={email} setEmail={setEmail}/>}
      {isCode&&<label className="jc-field"><span>{recoveryCode?t("Recovery code"):t("Verification code")}</span><input value={code} onChange={e=>setCode(e.target.value)} inputMode="numeric" autoComplete="one-time-code" required maxLength={24} placeholder={t("Enter email code")}/></label>}
      {!forgot&&!isCode&&<Password value={pass} setValue={setPass} fresh={register||reset}/>}
      {(register||reset)&&<Password label={t("Confirm password")} value={confirm} setValue={setConfirm} fresh/>}
      {mode==='login'&&<button disabled={busy} className="jc-text-button jc-forgot" type="button" onClick={()=>go('forgot')}>{t("Forgot password?")}</button>}
      <Action disabled={busy}>{busy?t("Please wait…"):reset?t("Update password"):register?t("Create account"):forgot?t("Send reset email"):isCode?t("Verify code"):t("Sign in")}</Action>
    </form>
    {mode==='login'?<p className="jc-auth-switch">{t("New to JurisChron?")+" "}<button disabled={busy} className="jc-text-button" type="button" onClick={()=>go('register')}>{t("Create account")}</button></p>:!reset?<button disabled={busy} className="jc-text-button jc-back" type="button" onClick={()=>go('login')}><ArrowLeft size={17}/>{t("Back to sign in")}</button>:<button disabled={busy} className="jc-text-button jc-back" type="button" onClick={async()=>{const result=await client.auth.signOut({scope:'local'});if(result.error)setError('Could not sign out. Try again.');else{leaveRecovery();go('login')}}}><ArrowLeft size={17}/>{t("Cancel and sign out")}</button>}
    {mode==='login'&&<button className="jc-text-button jc-back" type="button" disabled={busy} onClick={()=>go('signupCode')}>{t("Verify email / resend verification code")}</button>}
    {isCode&&<button className="jc-text-button jc-back" type="button" onClick={resend} disabled={busy}>{t(recoveryCode?"Resend recovery code":"Resend verification code")}</button>}
    {forgot&&<button className="jc-text-button jc-back" type="button" onClick={()=>go('recoveryCode')} disabled={busy}>{t("Already have a recovery code?")}</button>}
    <Notice error={error} message={message}/>
  </Shell>
}
function Profile({client,user,onSave,onCancel,onLogout}){
  useLanguage();
  const [name,setName]=useState(user.profile?.name||''),[age,setAge]=useState(user.profile?.age==null?'':String(user.profile.age)),[profession,setProfession]=useState(user.profile?.profession||'')
  const [busy,setBusy]=useState(false),[error,setError]=useState('')
  const [passwordOpen,setPasswordOpen]=useState(false),[newPassword,setNewPassword]=useState(''),[repeatPassword,setRepeatPassword]=useState(''),[passwordMessage,setPasswordMessage]=useState(''),[passwordError,setPasswordError]=useState('')
  async function updatePassword(e){
    e.preventDefault();if(busy)return;setBusy(true);setPasswordError('');setPasswordMessage('')
    try{await setAccountPassword(client,user.id,newPassword,repeatPassword);setNewPassword('');setRepeatPassword('');setPasswordMessage('Your JurisChron password is saved. You can now sign in using your email and this password.')}
    catch(e){setPasswordError(e.message)}finally{setBusy(false)}
  }
  async function submit(e){e.preventDefault();if(busy)return;setBusy(true);setError('');try{await onSave({name:name.trim(),age:age===''?null:Number(age),profession})}catch(e){setError(e.message)}finally{setBusy(false)}}
  return <Shell><Heading icon={UserRound} title={user.profile?t("Edit profile"):t("Complete your profile")} subtitle={t("Your profile is tied to your verified email.")}/>
    <form className="jc-auth-form" onSubmit={submit}>
      <label className="jc-field"><span>{t("Verified email")}</span><input readOnly value={user.email}/></label>
      <label className="jc-field"><span>{t("Full name")}</span><input required maxLength={200} value={name} onChange={e=>setName(e.target.value)} autoComplete="name" placeholder={t("Your full name")}/></label>
      <div className="jc-field-grid"><label className="jc-field"><span>{t("Age (optional)")}</span><input type="number" min="13" max="120" step="1" value={age} onChange={e=>setAge(e.target.value)} placeholder={t("Age")}/></label><label className="jc-field"><span>{t("Occupation")}</span><select required value={profession} onChange={e=>setProfession(e.target.value)}><option value="">{t("Select your role")}</option>{roles.map(([v,l])=><option key={v} value={v}>{t(l)}</option>)}</select></label></div>
      <Action disabled={busy}>{busy?t("Saving…"):t("Save profile")}</Action>
    </form><Notice error={error}/>
    {user.profile&&<><button className="jc-auth-button jc-secondary" type="button" disabled={busy} onClick={()=>{setPasswordOpen(v=>!v);setNewPassword('');setRepeatPassword('');setPasswordError('');setPasswordMessage('')}}><LockKeyhole size={17}/>{passwordOpen?t("Close password settings"):t("Set or change password")}</button>
    {passwordOpen&&<form className="jc-auth-form" onSubmit={updatePassword}>
      <p className="jc-auth-sub">{t("Create a separate password for this verified JurisChron account. Do not use your Google password.")}</p>
      <Password value={newPassword} setValue={setNewPassword} label={t("New JurisChron password")} fresh/>
      <Password value={repeatPassword} setValue={setRepeatPassword} label={t("Confirm new password")} fresh/>
      <Action disabled={busy}>{t("Save password")}</Action>
      <Notice error={passwordError} message={passwordMessage}/>
    </form>}</>}
    <button className="jc-text-button jc-back" type="button" disabled={busy} onClick={onCancel||onLogout}>{onCancel?t("Back to workspace"):t("Sign out")}</button>
  </Shell>
}
function Workspace({client,user,onEdit,onLogout}){
  useLanguage();
  const [cases,setCases]=useState([]),[selected,setSelected]=useState(''),[docs,setDocs]=useState([]),[title,setTitle]=useState(''),[file,setFile]=useState(null),[busy,setBusy]=useState(''),[error,setError]=useState(''),[message,setMessage]=useState(''),[nav,setNav]=useState(false)
  const [question,setQuestion]=useState(''),[research,setResearch]=useState(null),[page,setPage]=useState('cases')
  const input=useRef(null),lock=useRef(false),alive=useRef(true),active=useRef('')
  const api=useCallback(async(path,opts={})=>request(path,{...opts,session:await currentSession(client,user.id)}),[client,user.id])
  const list=useCallback(async()=>{const d=await api('/api/member/cases');if(!Array.isArray(d.cases))throw new Error('Unexpected case response.');if(alive.current)setCases(d.cases);return d.cases},[api])
  const listDocs=useCallback(async(id)=>{const d=await api('/api/member/cases/'+idPath(id)+'/documents');if(!Array.isArray(d.documents))throw new Error('Unexpected document response.');if(alive.current&&active.current===id)setDocs(d.documents)},[api])
  async function run(label,fn){if(lock.current)return;lock.current=true;setBusy(label);setError('');setMessage('');try{await fn()}catch(e){if(alive.current)setError(e.message)}finally{lock.current=false;if(alive.current)setBusy('')}}
  useEffect(()=>{alive.current=true;run('Loading cases…',list);return()=>{alive.current=false}},[list])
  function select(id){active.current=id;setSelected(id);setDocs([]);setFile(null);setQuestion('');setResearch(null);setNav(false);if(input.current)input.current.value=''}
  useEffect(()=>{if(!selected)return;const id=selected;listDocs(id).catch(e=>{if(alive.current&&active.current===id)setError(e.message)})},[selected,listDocs])
  async function create(e){e.preventDefault();await run('Creating case…',async()=>{const c=await api('/api/member/cases',{method:'POST',json:{title:title.trim()}});idPath(c.id);await list();setTitle('');select(c.id);setMessage('Case created.')})}
  const indexLabels={pending:'Ready to index',ready:'Indexed',partial:'Partially indexed',no_text:'No extractable text — OCR not available',failed:'Indexing failed — retry'}
  async function indexFile(documentId,caseId){
    setBusy('Extracting and indexing document…')
    const result=await api('/api/member/documents/'+idPath(documentId)+'/index',{method:'POST'})
    await listDocs(caseId);setResearch(null)
    setMessage((indexLabels[result.index_status]||'Index status unknown')+(result.chunk_count?' · '+result.chunk_count+' passages':''))
  }
  async function indexExisting(d){await run('Indexing document…',()=>indexFile(d.id,selected))}
  async function upload(e){e.preventDefault();await run('Uploading document…',async()=>{
    const id=selected;validateFile(file)
    const stored=await api('/api/member/cases/'+idPath(id)+'/documents?filename='+encodeURIComponent(file.name),{method:'POST',file})
    await listDocs(id);setFile(null);if(input.current)input.current.value='';setMessage('Document stored.')
    try{await indexFile(stored.id,id)}catch(e){setError('Document saved, but indexing could not complete. Use Index document to retry. '+e.message)}
  })}
  async function search(overview=false){await run(overview?'Reading case passages…':'Searching selected case…',async()=>{
    const id=selected;setResearch(null)
    const result=await api('/api/member/cases/'+idPath(id)+'/search',{method:'POST',json:{question:overview?'':question.trim(),overview}})
    if(!Array.isArray(result.sources))throw new Error('Unexpected search result.')
    if(alive.current&&active.current===id)setResearch({...result,overview,question:question.trim()})
  })}
  async function download(d){await run('Preparing download…',async()=>{const blob=await api('/api/member/documents/'+idPath(d.id)+'/download',{download:true});const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download=d.filename;a.click();setTimeout(()=>URL.revokeObjectURL(url),15000)})}
  const selectedCase=cases.find(c=>c.id===selected)
  return <div className="jc-cloud"><aside className={'cloud-sidebar'+(nav?' open':'')}><div className="jc-auth-wordmark"><span className="jc-auth-mark"><Scale size={25}/></span><div><strong>JurisChron AI</strong><small>{t("Legal workspace")}</small></div><button className="mobile-close cloud-icon" aria-label={t("Close navigation")} onClick={()=>setNav(false)}><X/></button></div>
    <nav aria-label={t("Workspace")}><button className={'cloud-nav '+(page==='cases'?'selected':'')} onClick={()=>{setPage('cases');setNav(false)}}><LibraryBig size={19}/>{t("Case Library")}</button><button className={'cloud-nav '+(page==='chat'?'selected':'')} onClick={()=>{setPage('chat');setNav(false)}}><MessageSquare size={19}/>JurisChron AI</button><button className="cloud-nav disabled" disabled><BookOpen size={19}/>{t("Legal Research")+" "}<small>{t("Coming soon")}</small></button><button className="cloud-nav" onClick={onEdit}><Settings size={19}/>{t("Account settings")}</button></nav>
    <div className="cloud-side-account"><UserRound size={20}/><div><b>{user.profile.name}</b><small>{user.email}</small></div><button className="cloud-icon" aria-label={t("Sign out")} onClick={onLogout}><LogOut size={20}/></button></div></aside>
    <main className="cloud-main">{page==='chat'?<CloudChat api={api} cases={cases} initialCase={selected} onMenu={()=>setNav(true)}/>:<><header className="cloud-top"><button className="cloud-icon mobile-menu" aria-label={t("Open navigation")} onClick={()=>setNav(true)}><Menu/></button><div><h1>{t("Case Library")}</h1><p>{t("Manage your private case files.")}</p></div><button disabled={!!busy} className="cloud-icon" aria-label={t("Refresh cases")} onClick={()=>run('Refreshing…',async()=>{await list();if(selected)await listDocs(selected)})}><RefreshCw size={20}/></button></header>
    <Notice error={error} message={message}/>{busy&&<p role="status" className="cloud-busy">{busy}</p>}
    <div className="cloud-grid"><section className="cloud-panel"><h2>{t("My cases")+" "}<span>{cases.length}</span></h2><form onSubmit={create} className="cloud-create"><label className="jc-field"><span>{t("New case title")}</span><input required maxLength={200} value={title} onChange={e=>setTitle(e.target.value)} placeholder={t("e.g. Sample contract dispute")}/></label><button disabled={!!busy||!title.trim()} className="jc-auth-button jc-primary"><Plus size={18}/>{t("Create case")}</button></form>
    <div className="cloud-cases">{cases.length===0?<p className="cloud-empty">{t("No cases yet. Create your first case.")}</p>:cases.map(c=><button disabled={!!busy} className={'cloud-case '+(c.id===selected?'active':'')} key={c.id} onClick={()=>select(c.id)}><FolderOpen size={21}/><span>{c.title}</span><ArrowRight size={16}/></button>)}</div></section>
    <section className="cloud-panel"><h2>{selectedCase?.title||t("Select a case")}</h2>{selectedCase?<><form className="cloud-upload" onSubmit={upload}><label className="jc-field"><span>{t("Add documents (PDF, DOCX, TXT · 10 MB max)")}</span><input ref={input} type="file" accept=".pdf,.docx,.txt" onChange={e=>setFile(e.target.files[0]||null)}/></label><button disabled={!!busy||!file} className="jc-auth-button jc-primary"><Upload size={18}/>{t("Upload document")}</button></form><h3>{t("Documents")}</h3>{docs.length===0?<p className="cloud-empty">{t("No documents in this case yet.")}</p>:docs.map(d=><div className="cloud-document" key={d.id}><FileText size={21}/><div><b>{d.filename}</b><small>{Math.ceil(d.size_bytes/1024)}{" "+t("KB ·")+" "}{d.uploaded?(indexLabels[d.index_status]||'Stored · ready to index')+(d.chunk_count?' · '+d.chunk_count+' passages':''):t("Upload incomplete — retry the same file")}</small></div>{d.uploaded&&!['ready','partial'].includes(d.index_status)&&<button type="button" className="cloud-icon cloud-index-button" title={t("Index document")} aria-label={t("Index document")+" "+d.filename} disabled={!!busy} onClick={()=>indexExisting(d)}><BookOpenCheck size={19}/>{t("Index")}</button>}<button className="cloud-icon" aria-label={t("Download")+" "+d.filename} disabled={!d.uploaded||!!busy} onClick={()=>download(d)}><Download size={19}/></button></div>)}</>:<div className="cloud-empty cloud-center"><FolderLock size={44}/><p>{t("Select a case to see its documents.")}</p></div>}</section></div>{selectedCase&&<section className="cloud-panel cloud-research"><h2><Search size={21}/>{" "+t("Document research")}</h2><p className="cloud-empty">{t("Search the indexed passages in")+" "}{selectedCase.title}{t(". Results are extracts, not AI-generated legal conclusions.")}</p>
      <form className="cloud-search" onSubmit={e=>{e.preventDefault();search(false)}}><label className="jc-field"><span>{t("Search terms or question")}</span><input required maxLength={500} value={question} onChange={e=>setQuestion(e.target.value)} placeholder={t("e.g. loan repayment date or petitioner")}/></label><div className="cloud-search-actions"><button type="submit" className="jc-auth-button jc-primary" disabled={!!busy||!question.trim()}><Search size={18}/>{" "+t("Search documents")}</button><button type="button" className="jc-auth-button jc-secondary" disabled={!!busy} onClick={()=>search(true)}>{t("Case passages")}</button></div></form>
      {research&&<div className="cloud-research-results"><h3>{research.overview?t("Selected case passages"):t("Matching passages")}</h3><p className="cloud-empty">{research.documents_indexed}{" "+t("of")+" "}{research.documents_total}{" "+t("documents indexed")}{research.documents_partial?' · '+research.documents_partial+t("partially indexed"):''}. {research.overview?t("Review the original files for complete context."):t("Matches are keyword-based; they do not establish legal findings.")}</p>{!research.sources.length?<p role="status" className="cloud-empty">{t("No relevant indexed passage found. Index your files, try a specific keyword, or review the full document.")}</p>:research.sources.map((source,i)=><article className="cloud-source" key={source.document_id+'-'+source.chunk_no}><div className="cloud-source-head"><b>[S{i+1}] {source.filename}</b><span>{source.page_no?t("PDF page")+" "+source.page_no:t("Passage")+" "+(source.chunk_no+1)}</span><button className="cloud-icon" aria-label={t("Download source")+" "+source.filename} disabled={!!busy} onClick={()=>download({id:source.document_id,filename:source.filename})}><Download size={17}/></button></div><p>{source.content}</p></article>)}</div>}
    </section>}</>}</main></div>
}
// An unexpected render or lazy import error must not erase the workspace UI.
class WorkspaceRecovery extends Component {
  state={failed:false}
  static getDerivedStateFromError(){return {failed:true}}
  openNew=()=>{
    // Forget only the selected conversation, not the conversation or its data.
    try{localStorage.removeItem('jurischron.cloud.active.'+this.props.uid)}catch{}
    location.replace('/')
  }
  render(){
    if(this.state.failed)return <Shell><Heading title={t("Workspace could not open")} subtitle={t("Your saved cases and conversations have not been deleted.")}/>
      <button className="jc-auth-button jc-primary" onClick={()=>location.reload()}>{t("Retry workspace")+" "}<RefreshCw size={18}/></button>
      <button className="jc-text-button jc-back" onClick={this.openNew}>{t("Open a new conversation")}</button>
      <button className="jc-text-button jc-back" onClick={this.props.onLogout}>{t("Sign out")}</button>
    </Shell>
    return this.props.children
  }
}
export default function App(){
  useLanguage();
  const [client,setClient]=useState(null),[session,setSession]=useState(null),[booting,setBooting]=useState(true),[error,setError]=useState(''),[authNotice,setAuthNotice]=useState(''),[resetMessage,setResetMessage]=useState(''),[recovery,setRecovery]=useState(false),[user,setUser]=useState(null),[profileError,setProfileError]=useState(''),[editing,setEditing]=useState(false),[retry,setRetry]=useState(0),[profileRetry,setProfileRetry]=useState(0)
  const recoveryFlag=useRef(false), callbackHandled=useRef(false)
  const [storedSession]=useState(()=>{try{return hasStoredSession(localStorage)}catch{return true}})
  const [authView,setAuthView]=useState(()=>initialEntranceView({callbackRequested,recoveryRequested,pendingRecovery,pendingSignup,pathname:location.pathname}))
  function openAuth(view){setAuthView(view);window.scrollTo(0,0)}
  function openHome(){setAuthNotice('');setResetMessage('');setAuthView(null);window.scrollTo(0,0)}
  useEffect(()=>{let cancelled=false,subscription;setBooting(true);setError('')
    cloudClient().then(async c=>{
      if(cancelled)return
      const {data}=c.auth.onAuthStateChange((event,s)=>{
        if(cancelled)return
        if(event==='PASSWORD_RECOVERY'&&s){recoveryFlag.current=true;rememberRecovery(s.user.id);setRecovery(true)}
        if(event==='SIGNED_OUT'){recoveryFlag.current=false;rememberRecovery(null);setRecovery(false)}
        setSession(s??null)
      });subscription=data.subscription
      let {data:initial,error:initError}=await c.auth.getSession()
      if(cancelled)return
      if(!callbackHandled.current&&(callbackRequested||recoveryRequested)){
        callbackHandled.current=true
        const code=callback.searchParams.get('code')
        const flowId=callback.searchParams.get('sb_flow_id')
        let exchanged=null
        if(!callbackFailed&&code&&code.length<=512){
          const result=await c.auth.exchangeCodeForSession(code,flowId?{flowId}:undefined)
          if(!result.error){
            exchanged=result.data.session
            if(exchanged&&result.data.redirectType==='recovery'){recoveryFlag.current=true;rememberRecovery(exchanged.user.id);setRecovery(true)}
          }
        }
        if(cancelled)return
        if(!exchanged||(recoveryRequested&&!recoveryFlag.current)){
          setAuthNotice('This verification or recovery link could not be completed. Request a new recovery email and enter the code, or open its link in the same browser.')
          if(exchanged||initial.session){const out=await c.auth.signOut({scope:'local'});if(out.error)throw new Error('Previous session could not be cleared. Retry the connection.')}
          setSession(null)
        }else setSession(exchanged)
      }else{
        if(initial.session&&recoveryUser()===initial.session.user.id){recoveryFlag.current=true;setRecovery(true)}
        setSession(initial.session??null)
        if(initError)setAuthNotice('Your previous session could not be restored. Please sign in again.')
      }
      if(cancelled)return
      stripCallback();setClient(c);setBooting(false)
    }).catch(e=>{if(!cancelled){setError(e.message);setBooting(false)}})
    return()=>{cancelled=true;subscription?.unsubscribe()}
  },[retry])
  const uid=session?.user?.id
  const notifiedSession=useRef(null)
  useEffect(()=>{let active=true;setUser(null);setEditing(false);setProfileError('')
    if(!uid||!client||recovery)return
    // Start loading the workspace JS while the account is verified; never render
    // protected content until the verified profile is returned.
    loadWorkspace().catch(()=>{})
    verifiedProfile(client,uid).then(u=>{if(active)setUser(u)}).catch(e=>{if(active)setProfileError(e.message)})
    return()=>{active=false}
  },[uid,client,recovery,profileRetry])
  useEffect(()=>{
    if(recovery||!client||!uid||user?.id!==uid)return
    let active=true
    currentSession(client,uid).then(s=>{
      if(!active||notifiedSession.current===s.access_token)return
      notifiedSession.current=s.access_token
      // This best-effort security alert must never block sign-in.
      return request('/api/auth/login-notice',{session:s,method:'POST'})
    }).catch(()=>{})
    return()=>{active=false}
  },[client,uid,user?.id,recovery])
  async function logout(){if(!client)return;const {error}=await client.auth.signOut({scope:'local'});if(error){setProfileError('Sign out could not be completed. Retry.');return}setUser(null);setSession(null);setEditing(false);setAuthNotice('');setAuthView('login')}
  async function saveProfile(data){const s=await currentSession(client,uid);const d=await request('/api/auth/profile',{session:s,method:'PUT',json:data});if(d.user?.id!==uid)throw new Error('Account verification failed.');setUser(d.user);setEditing(false)}
  if((booting||error)&&canShowEarlyEntrance({session,recovery,authView,authNotice,resetMessage,storedSession}))return <PublicLanding onSignIn={()=>openAuth('login')} onRegister={()=>openAuth('register')}/>
  if(booting||error)return <Shell><Heading title={error?t("Connection unavailable"):t("Connecting securely…")} subtitle={error||t("Connecting to JurisChron.")}/>{error&&<button className="jc-auth-button jc-primary" onClick={()=>setRetry(n=>n+1)}>{t("Retry connection")+" "}<RefreshCw size={18}/></button>}</Shell>
  if(showPublicEntrance({session,recovery,authView,authNotice,resetMessage}))return <PublicLanding onSignIn={()=>openAuth('login')} onRegister={()=>openAuth('register')}/>
  if(recovery||!session)return <Login key={recovery?'recovery':authView||'login'} initialMode={authView} onHome={!recovery&&!callbackRequested&&!recoveryRequested&&!pendingRecovery&&!pendingSignup?openHome:undefined} client={client} session={session} recovery={recovery} callbackError={authNotice} callbackMessage={resetMessage} leaveRecovery={(message='')=>{recoveryFlag.current=false;rememberRecovery(null);setRecovery(false);setAuthNotice('');setResetMessage(message)}}/>
  if(profileError||!user||user.id!==uid)return <Shell><Heading title={profileError?t("Account verification needed"):t("Opening your workspace…")} subtitle={profileError||t("Checking your verified account and private workspace.")}/>{profileError&&<button className="jc-auth-button jc-primary" onClick={()=>setProfileRetry(n=>n+1)}>{t("Retry")+" "}<RefreshCw size={18}/></button>}<button className="jc-text-button jc-back" onClick={logout}>{t("Sign out")}</button></Shell>
  if(!user.profile||editing)return <Profile key={uid} client={client} user={user} onSave={saveProfile} onCancel={user.profile?()=>setEditing(false):null} onLogout={logout}/>
  return <WorkspaceRecovery key={uid} uid={uid} onLogout={logout}><Suspense fallback={<Shell><Heading title={t("Opening your workspace…")} subtitle={t("Loading JurisChron.")}/></Shell>}><OriginalWorkspace client={client} user={user} onEdit={()=>setEditing(true)} onLogout={logout}/></Suspense></WorkspaceRecovery>
}


