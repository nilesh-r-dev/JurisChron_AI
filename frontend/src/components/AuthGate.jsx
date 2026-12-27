import { createContext, useContext, useEffect, useState, useRef } from 'react';
import { Scale, ShieldCheck, LogOut, LockKeyhole, ArrowRight, RefreshCw, Mail, Eye, EyeOff, ArrowLeft, UserRound, CheckCircle2, BookOpen, FolderLock } from 'lucide-react';
import './AuthGate.css';
// JURISCHRON_MEMBER_WORKSPACE_V1

const AuthContext = createContext(null);
export function useWorkspaceAccountActions(){return useContext(AuthContext);}
export function useWorkspaceAccount(){return useContext(AuthContext)?.user||null;}
const ORIGIN = window.location.origin;
// JC_NETWORK_ORIGIN_V1
// JURISCHRON_VERIFICATION_CODE_FLOW_V1
function verificationToken(value, action) {
  let code = String(value || '').trim();
  if (code.startsWith('http://') || code.startsWith('https://')) {
    try {
      const link = new URL(code);
      if (link.origin !== ORIGIN || link.searchParams.get('auth_action') !== action) return '';
      code = new URLSearchParams(link.hash.slice(1)).get('token') || '';
    } catch { return ''; }
  }
  return /^[A-Za-z0-9_-]{43}$/.test(code) ? code : '';
}
const errors = { lan_google:'Google login requires the original localhost address or a registered public HTTPS domain. On the local network, use an email/password account.', state:'This sign-in attempt expired. Please try again.', cancelled:'Google sign-in was cancelled or this account is not an approved test user.', identity:'Google could not verify your identity.', provider:'Could not complete Google sign-in. Check the authentication backend.', method:'This address has a verified password account. Sign in with your email and password instead.' };
const roles = [['student','Student'],['lawyer','Lawyer / Advocate'],['researcher','Legal researcher'],['other','Other']];

function GoogleMark(){return <span className="jc-google-mark" aria-hidden="true"><span>G</span></span>}
function Password({ value, setValue, label='Password', autoComplete='current-password', newPassword=false }) {
  const [visible,setVisible]=useState(false);
  return <label className="jc-field"><span>{label}</span><span className="jc-input-wrap"><LockKeyhole size={17}/><input type={visible?'text':'password'} required minLength={newPassword?15:1} maxLength={128} value={value} onChange={e=>setValue(e.target.value)} autoComplete={autoComplete} placeholder={newPassword?'At least 15 characters':'Enter your password'}/><button type="button" className="jc-eye" aria-label={visible?'Hide password':'Show password'} onClick={()=>setVisible(!visible)}>{visible?<EyeOff size={17}/>:<Eye size={17}/>}</button></span></label>
}
function EmailField({value,setValue}){return <label className="jc-field"><span>Email address</span><span className="jc-input-wrap"><Mail size={18}/><input type="email" value={value} onChange={e=>setValue(e.target.value)} autoComplete="email" required maxLength={254} placeholder="you@example.com"/></span></label>}
function ProfileFields({name,setName,age,setAge,profession,setProfession}){return <><label className="jc-field"><span>Full name</span><span className="jc-input-wrap"><UserRound size={18}/><input value={name} onChange={e=>setName(e.target.value)} autoComplete="name" minLength={2} maxLength={100} required placeholder="Your full name"/></span></label><div className="jc-field-grid"><label className="jc-field"><span>Age <small>(optional)</small></span><input type="number" min="13" max="120" value={age} onChange={e=>setAge(e.target.value)} placeholder="Age"/></label><label className="jc-field"><span>Occupation</span><select required value={profession} onChange={e=>setProfession(e.target.value)}><option value="">Select your role</option>{roles.map(([v,l])=><option key={v} value={v}>{l}</option>)}</select></label></div></>}

export function AccountControl(){const auth=useContext(AuthContext);if(!auth?.user)return null;return <div className="jc-account-wrap"><button type="button" className="jc-account-control" title="Edit account profile" onClick={auth.openProfile}><span className="jc-avatar">{(auth.user.name||auth.user.email).slice(0,1).toUpperCase()}</span><span className="jc-account-email">{auth.user.name}</span></button><button type="button" className="jc-account-control" title="Sign out" aria-label="Sign out" onClick={auth.logout} disabled={auth.signingOut}><LogOut size={17}/></button></div>}

export default function AuthGate({children}) {
  const initial = useRef(null);
  if(initial.current===null){const query=new URLSearchParams(window.location.search),action=query.get('auth_action');initial.current={action:['verify','reset'].includes(action)?action:'login',token:new URLSearchParams(window.location.hash.slice(1)).get('token')||'',error:errors[query.get('login_error')]||''};}
  const [mode,setMode]=useState(initial.current.action),[linkToken,setLinkToken]=useState(initial.current.token),[user,setUser]=useState(null),[loading,setLoading]=useState(true),[offline,setOffline]=useState(false),[mailReady,setMailReady]=useState(false),[busy,setBusy]=useState(false),[signingOut,setSigningOut]=useState(false),[editing,setEditing]=useState(false),[error,setError]=useState(initial.current.error),[message,setMessage]=useState('');
  const [email,setEmail]=useState(''),[password,setPassword]=useState(''),[confirm,setConfirm]=useState(''),[name,setName]=useState(''),[age,setAge]=useState(''),[profession,setProfession]=useState('');
  const correctOrigin=ORIGIN==='http://127.0.0.1:5173'||window.location.protocol==='https:';
  const blocked=loading||offline||!correctOrigin||busy;
  const profileData={name,age:age===''?null:Number(age),profession};
  async function refresh(){
    if(!correctOrigin){setLoading(false);return;}
    try {const r=await fetch('/api/auth/status',{credentials:'same-origin',cache:'no-store'}); if(!r.ok)throw Error();const d=await r.json();if(typeof d.authenticated!=='boolean'||typeof d.email_configured!=='boolean'||d.local_origin!==ORIGIN)throw Error();setUser(d.authenticated?d.user:null);setMailReady(d.email_configured);setOffline(false);}
    catch{setUser(null);setOffline(true);}finally{setLoading(false);}
  }
  useEffect(()=>{if(window.location.search||window.location.hash)window.history.replaceState(null,'',window.location.pathname);refresh();const timer=setInterval(refresh,60000);window.addEventListener('focus',refresh);window.addEventListener('jc-auth-expired',refresh);return()=>{clearInterval(timer);window.removeEventListener('focus',refresh);window.removeEventListener('jc-auth-expired',refresh);};},[]);
  useEffect(()=>{if(user){setName(user.profile?.name||user.name||'');setAge(user.profile?.age!=null?String(user.profile.age):'');setProfession(user.profile?.profession||'');}},[user?.id,user?.profile?.name,user?.profile?.age,user?.profile?.profession]);
  function go(next){setMode(next);setError('');setMessage('');setPassword('');setConfirm('');if(!['verify','reset'].includes(next))setLinkToken('');}
  function openProfile(){setEditing(true);setError('');setMessage('');}
  async function post(path,data){const r=await fetch('/api'+path,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});let d;try{d=await r.json()}catch{throw Error('Authentication server unavailable.');}if(!r.ok)throw Error(d.detail||'Request failed. Please try again.');return d;}
  async function logout(){if(signingOut)return;setSigningOut(true);try{const r=await fetch('/api/auth/logout',{method:'POST',credentials:'same-origin'});if(!r.ok&&r.status!==401)throw Error();window.location.replace('/');}catch{setError('Sign out failed. Check the backend and retry.');}finally{setSigningOut(false);}}
  async function submit(e){e.preventDefault();if(blocked)return;setError('');setMessage('');setBusy(true);try{
      if(mode==='login'){await post('/auth/local/login',{email,password});setPassword('');await refresh();}
      else if(mode==='register'){const r=await post('/auth/local/register',{email,...profileData});go('verify');setLinkToken('');setMessage(r.message);}
      else if(mode==='forgot'){const r=await post('/auth/local/forgot',{email});go('reset');setLinkToken('');setMessage(r.message);}
      else if(mode==='verify'||mode==='reset'){if(!verificationToken(linkToken,mode))throw Error('Paste the code or full link from your verification or recovery email.');if(password!==confirm)throw Error('The passwords do not match.');const d=await post('/auth/local/'+mode,{token:verificationToken(linkToken,mode),password});go('login');setMessage(d.message);await refresh();}
    }catch(e){setError(e.message||'Request failed.');}finally{setBusy(false);}}
  async function saveProfile(e){e.preventDefault();setBusy(true);setMessage('');setError('');try{const d=await post('/auth/profile',profileData);setUser(d.user);setEditing(false);setMessage('Profile saved.');}catch(e){setError(e.message);}finally{setBusy(false);}}
  const inLinkFlow=mode==='verify'||mode==='reset';
  if((user?.workspace_ready||(user?.member_workspace_ready&&user?.profile))&&!inLinkFlow){return <AuthContext.Provider key={user.id} value={{user,logout,signingOut,openProfile}}>{!editing&&error&&<div className="jc-auth-inline-error" role="alert">{error}</div>}{children}{editing&&<div className="jc-profile-overlay" role="dialog" aria-modal="true" aria-label="Edit your profile"><div className="jc-auth-card"><div className="jc-auth-card-inner"><h2>Edit your profile</h2><p className="jc-auth-sub">{user.email}</p><form className="jc-auth-form" onSubmit={saveProfile}><ProfileFields {...{name,setName,age,setAge,profession,setProfession}}/><button className="jc-auth-button jc-primary" disabled={busy}>{busy?'Saving…':'Save profile'}</button><button type="button" className="jc-auth-button jc-secondary" onClick={()=>setEditing(false)}>Cancel</button></form>{error&&<div className="jc-auth-error" role="alert">{error}</div>}</div></div></div>}</AuthContext.Provider>}
  const profileScreen=!!user&&!inLinkFlow&&(editing||!user.profile);
  const memberScreen=!!user&&!inLinkFlow&&!profileScreen;
  const heading=profileScreen?'Complete your profile':memberScreen?'Your account is ready':mode==='register'?'Create your account':mode==='forgot'?'Reset your password':mode==='verify'?'Verify your email':mode==='reset'?'Choose a new password':'Welcome back';
  const sub=profileScreen?'Tell us a little about yourself.':memberScreen?'Your identity is verified.':mode==='register'?'Create a personal JurisChron account.':mode==='forgot'?'We’ll send a secure link to your verified email.':mode==='verify'?'Enter the code sent to your email and create your password.':mode==='reset'?'Enter your recovery code and choose a new password.':'Sign in to your legal workspace.';
  return <main className="jc-auth-screen">
    <section className="jc-auth-brand"><div className="jc-auth-wordmark"><span className="jc-auth-mark"><Scale size={29} strokeWidth={1.6}/></span><div><strong>JurisChron AI</strong><small>Legal intelligence</small></div></div>
      <div className="jc-auth-hero"><div className="jc-hero-graphic" aria-hidden="true"><div className="jc-orbit jc-orbit-one"/><div className="jc-orbit jc-orbit-two"/><div className="jc-orbit jc-orbit-three"/><div className="jc-hero-glass"><Scale size={105} strokeWidth={1.05}/></div></div><h1>Clarity in<br/>every case.</h1><p>Research judgments. Manage case evidence. Explore legal questions with your AI assistant.</p><div className="jc-trust-row"><span><FolderLock size={16}/> Protected records</span><span><ShieldCheck size={16}/> Secure sign-in</span></div></div><p className="jc-auth-foot">JurisChron AI · Local workspace</p></section>
    <section className="jc-auth-main"><div className="jc-auth-card"><div className="jc-card-glow" aria-hidden="true"/><div className="jc-auth-card-inner"><div className="jc-auth-symbol">{memberScreen?<CheckCircle2 size={24}/>:profileScreen||mode==='register'?<UserRound size={24}/>:<LockKeyhole size={24}/>}</div><h2>{heading}</h2><p className="jc-auth-sub">{sub}</p>
      {!correctOrigin&&<div className="jc-auth-notice">Use the configured secure HTTPS address, or localhost on the server computer.</div>}
      {offline&&<div className="jc-auth-notice" role="alert">Authentication backend unavailable or address does not match server configuration. <button className="jc-text-button" onClick={refresh}><RefreshCw size={15}/> Retry</button></div>}
      {profileScreen?<form onSubmit={saveProfile} className="jc-auth-form"><ProfileFields {...{name,setName,age,setAge,profession,setProfession}}/><button className="jc-auth-button jc-primary" disabled={busy||offline}>{busy?'Saving…':'Save profile'}<ArrowRight size={18}/></button><button type="button" className="jc-text-button" onClick={user.workspace_ready?()=>setEditing(false):logout}>{user.workspace_ready?'Back to workspace':'Sign out'}</button></form>:memberScreen?<><div className="jc-auth-notice"><strong>{user.name}</strong><span>{user.email}</span>Your separate case and chat workspace is not provisioned yet. Existing owner records remain protected.</div><button type="button" className="jc-auth-button jc-primary" onClick={openProfile}>Edit profile <UserRound size={18}/></button><button type="button" className="jc-auth-button jc-secondary" onClick={logout} disabled={signingOut}>Sign out <LogOut size={17}/></button></>:<>
      {mode==='login'&&<><button type="button" className="jc-auth-button jc-google" disabled={blocked} onClick={()=>window.location.assign('/api/auth/google/start')}><GoogleMark/>Continue with Google<ArrowRight size={17}/></button><div className="jc-divider"><span/>or use email<span/></div></>}
      <form onSubmit={submit} className="jc-auth-form">
        {mode==='register'&&<ProfileFields {...{name,setName,age,setAge,profession,setProfession}}/>}
        {!inLinkFlow&&<EmailField {...{value:email,setValue:setEmail}}/>}
        {inLinkFlow&&<label className="jc-field"><span>{mode==='verify'?'Email verification code or full link':'Password reset code or full link'}</span><span className="jc-input-wrap"><Mail size={17}/><input type="password" value={linkToken} onChange={e=>setLinkToken(e.target.value)} required autoComplete="off" spellCheck={false} maxLength={512} placeholder="Paste the code from your email"/></span><small>{verificationToken(linkToken,mode)?'Code received. Enter your new password.':'Check your email (including Spam) and paste the private code or complete link.'}</small></label>}
        {(mode==='login'||inLinkFlow)&&<Password value={password} setValue={setPassword} newPassword={inLinkFlow} autoComplete={inLinkFlow?'new-password':'current-password'}/>}
        {inLinkFlow&&<Password value={confirm} setValue={setConfirm} label="Confirm password" newPassword autoComplete="new-password"/>}
        {mode==='login'&&<button type="button" className="jc-text-button jc-forgot" onClick={()=>go('forgot')}>Forgot password?</button>}
        {!mailReady&&['register','forgot'].includes(mode)&&!offline&&!loading&&<div className="jc-auth-notice">Email delivery is not configured yet. You can continue with Google.</div>}
        <button className="jc-auth-button jc-primary" disabled={blocked||(['register','forgot'].includes(mode)&&!mailReady)||(inLinkFlow&&!verificationToken(linkToken,mode))}>{busy?'Please wait…':mode==='login'?'Sign in':mode==='register'?'Send verification email':mode==='forgot'?'Send reset link':mode==='verify'?'Verify and create account':'Change password'}<ArrowRight size={18}/></button>
      </form>
      {mode==='login'?<p className="jc-auth-switch">New to JurisChron? <button className="jc-text-button" onClick={()=>go('register')}>Create account</button></p>:<button className="jc-text-button jc-back" onClick={()=>go('login')}><ArrowLeft size={16}/> Back to sign in</button>}
      {mode==='login'&&<div className="jc-auth-switch" style={{marginTop:12}}><button type="button" className="jc-text-button" onClick={()=>go('verify')}>Have a verification code?</button></div>}
      {mode==='forgot'&&<p className="jc-auth-switch"><button type="button" className="jc-text-button" onClick={()=>go('reset')}>Have a reset code?</button></p>}
      {mode==='login'&&<p className="jc-auth-small">Use your JurisChron password, not your Gmail password.</p>}
      </>}
      {error&&<div className="jc-auth-error" role="alert">{error}</div>}{message&&<div className="jc-auth-success" role="status"><CheckCircle2 size={18}/><span>{message}</span></div>}
    </div></div><div className="jc-auth-main-foot"><LockKeyhole size={14}/> Account authentication · Local development</div></section>
  </main>;
}
