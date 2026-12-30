import publicAuthConfig from './publicAuthConfig.js'
const PROJECT = 'https://loxpzgmgbuigwgkmpatx.supabase.co'
const clientKeys = new WeakMap()
const MAX_BYTES = 10 * 1024 * 1024
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
export function idPath(value) {
  if (typeof value !== 'string' || !UUID.test(value)) throw new Error('Invalid record identifier.')
  return encodeURIComponent(value)
}
const transientStatus = status => [408,500,502,503,504].includes(status)
export class ApiRequestError extends Error {
  constructor(message, status = 0, retryable = false, notSent = false) {
    super(message); this.status = status; this.retryable = retryable; this.notSent = notSent
  }
}
export async function request(path, { session, method = 'GET', json, file, download = false, timeout = 115000 } = {}) {
  // No caller-provided origin and no credentials in URLs.
  if (!path.startsWith('/api/') || path.startsWith('//')) throw new Error('Invalid API path.')
  const headers = new Headers({ Accept: download ? 'application/octet-stream' : 'application/json' })
  if (session?.access_token) headers.set('Authorization', 'Bearer ' + session.access_token)
  if (json !== undefined) headers.set('Content-Type', 'application/json')
  if (file) headers.set('Content-Type', 'application/octet-stream')
  let r
  try {
    r = await fetch(path, { method, headers, body: file ?? (json === undefined ? undefined : JSON.stringify(json)), cache: 'no-store', credentials: 'omit', redirect: 'error', signal: AbortSignal.timeout(timeout) })
  } catch { throw new ApiRequestError('The connection was interrupted. Please try again shortly.',0,true) }
  if (!r.ok) {
    const errors = {401:'Your session is no longer valid. Sign out and sign in again.',403:'This record is not available to your account.',404:'The requested record was not found.',409:'The workspace limit was reached or the file could not be stored.',413:'The file is too large.',415:'Only PDF, DOCX, TXT, JPG, PNG and WEBP are supported.',422:'Please check your input or file format.',429:'Too many requests. Wait briefly before retrying.'}
    if (r.status === 409) {
      let detail
      try { detail = (await r.json()).detail } catch { /* Use the generic message for unknown responses. */ }
      const conflicts = new Map([
        ['Conversation turn limit reached', 'This conversation is full. Start a new conversation.'],
        ['Conversation limit reached', 'Conversation limit reached. Remove an unused conversation or select an existing one.'],
        ['A response is already being generated', 'A previous answer is still being prepared. Reopen that conversation and wait for it to finish.'],
        ['Conversation changed; refresh and try again', 'This conversation changed. Reopen it to see the latest answer.'],
        ['Request identifier already used', 'This question no longer matches the saved request. Please send it as a new question.'],
        ['Document quota reached', 'Document limit reached. Use an existing document or remove a document you no longer need.'],
        ['Learning Studio item limit reached.', 'Learning Studio has reached its limit of 500 private documents and teaching entries.'],
        ['Cloud database storage limit reached.', 'The database has reached its storage safety limit. Review database usage before uploading again.'],
        ['Case quota reached', 'Case limit reached. Select an existing case or contact the workspace owner.'],
        ['Storage rejected the file or it already exists', 'The file could not be stored. Retry the upload or use the existing document.'],
        ['Existing stored file does not match the upload', 'An existing stored file does not match this upload. Please retry with the correct file.'],
      ])
      throw new ApiRequestError(conflicts.get(detail) ?? errors[409],409)
    }
    if (r.status === 429) {
      let detail
      try { detail = (await r.json()).detail } catch {}
      if(detail === 'Daily chat limit reached') throw new ApiRequestError('Daily question limit reached. Please try again later.',429)
    }
    throw new ApiRequestError(transientStatus(r.status) ? 'The service is temporarily unavailable. Please try again shortly.' : (errors[r.status] ?? 'Could not complete your request. Please retry.'),r.status,transientStatus(r.status))
  }
  if (download) {
    if (!r.headers.get('content-type')?.startsWith('application/octet-stream')) throw new Error('Unexpected download response.')
    return r.blob()
  }
  if (!r.headers.get('content-type')?.includes('application/json')) throw new ApiRequestError('The service returned an unexpected response. Please try again shortly.',r.status,true)
  try { return await r.json() } catch { throw new ApiRequestError('The service returned an incomplete response. Please try again shortly.',r.status,true) }
}
function validateAuthConfig(config) {
  if (config?.configured !== true || config.provider !== 'supabase' || config.url !== PROJECT || !/^sb_publishable_[A-Za-z0-9_-]{10,250}$/.test(config.publishable_key)) throw new Error('Sign-in is temporarily unavailable. Please try again.')
  return config
}
// A single shared, bounded readiness check per browser. It is triggered only
// by a visit or a real workspace request, never by a keep-alive timer.
export function createBackendReadiness(probe, {now=Date.now, pause=ms=>new Promise(resolve=>setTimeout(resolve,ms)), attempts=4, ttl=45000, delay=2000}={}) {
  let lastReady=null, flight=null, waiting=null
  function check() {
    if (!flight) {
      flight=Promise.resolve().then(probe).then(value=>{lastReady=now();return value},error=>{lastReady=null;throw error}).finally(()=>{flight=null})
    }
    return flight
  }
  function ensure() {
    if(lastReady!==null && now()-lastReady<ttl) return Promise.resolve()
    if(!waiting) waiting=(async()=>{
      for(let i=0;i<attempts;i++){
        try{await check();return}
        catch(error){
          if(!error.retryable || i===attempts-1)throw new ApiRequestError('The service is not ready yet. Your request has not been sent. Please try again shortly.',error.status??0,true,true)
          await pause(delay)
        }
      }
    })().finally(()=>{waiting=null})
    return waiting
  }
  return {check,ensure,invalidate:()=>{lastReady=null}}
}
const readiness=createBackendReadiness(()=>request('/api/auth/config',{timeout:20000}).then(validateAuthConfig))
export const ensureBackendReady=()=>readiness.ensure()
export async function workspaceRequest(client,uid,path,opts={}) {
  await ensureBackendReady()
  // Refresh the bearer after waiting, not before. Never send old-account data.
  const send=async()=>request(path,{...opts,session:await currentSession(client,uid)})
  try { return await send() }
  catch(error){
    if(!error.retryable)throw error
    readiness.invalidate()
    // Only safe reads can be repeated here. The chat adapter handles
    // idempotent turn submission; uploads and edits are never replayed.
    if((opts.method??'GET')!=='GET')throw error
    await ensureBackendReady()
    return send()
  }
}
export async function resolveAuthConfig() {
  // A normal visit wakes the API concurrently. Never wait for Render before
  // showing sign-in when the public browser configuration is still valid.
  const backend = readiness.check()
  const direct = (async () => {
    const config = validateAuthConfig(publicAuthConfig)
    const response = await fetch(PROJECT + '/auth/v1/settings', {
      headers: { apikey: config.publishable_key, Accept: 'application/json' },
      cache: 'no-store', credentials: 'omit', redirect: 'error',
      signal: AbortSignal.timeout(5000),
    })
    if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) throw new Error('Public authentication configuration unavailable')
    const settings = await response.json()
    if (!settings || typeof settings.external !== 'object' || !settings.external) throw new Error('Unexpected authentication configuration')
    return config
  })()
  // A rotated or unavailable publishable key falls back to the current
  // backend config. Both paths validate the expected project and key type.
  try { return await Promise.any([direct, backend]) }
  catch { throw new Error('Sign-in is temporarily unavailable. Please try again.') }
}
export async function cloudClient() {
  // Download the auth SDK in parallel with provider discovery, after the public
  // entrance can render. The pinned configuration still has to validate.
  const [config, {createClient}] = await Promise.all([resolveAuthConfig(), import('@supabase/supabase-js')])
  const client = createClient(PROJECT, config.publishable_key, {
    auth: { flowType:'pkce', persistSession:true, autoRefreshToken:true, detectSessionInUrl:false, storageKey:'jc-cloud-auth-v1' },
  })
  clientKeys.set(client, config.publishable_key)
  return client
}
// Public provider settings contain no OAuth client secret. Never navigate to a disabled provider.
export async function startGoogleSignIn(client, origin, key = clientKeys.get(client)) {
  let settings
  try {
    if (!key) throw new Error('Missing public key')
    const response = await fetch(PROJECT + '/auth/v1/settings', {headers:{apikey:key, Accept:'application/json'},cache:'no-store',credentials:'omit',redirect:'error',signal:AbortSignal.timeout(12000)})
    if (!response.ok) throw new Error('Provider check failed')
    settings = await response.json()
  } catch { throw new Error('Google sign-in could not be checked. Please retry shortly.') }
  if (settings.external?.google !== true) throw new Error('Google sign-in is not enabled. Use email sign-in instead if you have a password.')
  const {error} = await client.auth.signInWithOAuth({provider:'google',options:{redirectTo:origin+'/',queryParams:{prompt:'select_account'}}})
  if (error) throw new Error(authError(error))
}
export async function currentSession(client, uid) {
  const {data,error} = await client.auth.getSession()
  if(error || !data.session || data.session.user.id !== uid) throw new Error('Your session changed. Please sign in again.')
  return data.session
}
// These are the same two authenticated Supabase endpoints used by GET
// /api/auth/status. The profile RPC independently requires a verified email
// and a current session and has no caller-supplied user identifier.
// Only the profile is loaded here; all private case/chat APIs stay on Render.
export async function verifiedProfile(client, uid, key = clientKeys.get(client)) {
  const session = await currentSession(client, uid)
  if (!key) {
    const {user}=await request('/api/auth/status',{session})
    if(!user || user.id!==uid)throw new AccountVerificationError()
    await currentSession(client,uid)
    return user
  }
  const headers = {apikey:key, Authorization:'Bearer '+session.access_token, Accept:'application/json'}
  async function direct(path, body) {
    const response = await fetch(PROJECT+path, {
      method:body === undefined ? 'GET' : 'POST',
      headers:body === undefined ? headers : {...headers, 'Content-Type':'application/json'},
      body:body === undefined ? undefined : JSON.stringify(body),
      cache:'no-store', credentials:'omit', redirect:'error', signal:AbortSignal.timeout(8000)
    })
    if (response.status === 401 || response.status === 403) throw new AccountVerificationError()
    if (!response.ok || !response.headers.get('content-type')?.includes('application/json'))
      throw new Error('Profile service unavailable.')
    return response.json()
  }
  let user
  try {
    const verified = await direct('/auth/v1/user')
    if (verified?.id !== uid || !verified.email || !verified.email_confirmed_at) throw new AccountVerificationError()
    const profile = await direct('/rest/v1/rpc/jc_get_profile', {})
    if (profile !== null && (!profile || typeof profile !== 'object' || Array.isArray(profile))) throw new Error('Profile service unavailable.')
    user = {id:verified.id,email:verified.email,profile}
  } catch(error) {
    // Never treat an explicit denial or mismatched identity as a successful login.
    if (error instanceof AccountVerificationError) throw error
    user = (await request('/api/auth/status',{session})).user
  }
  if (!user || user.id !== uid) throw new AccountVerificationError()
  await currentSession(client, uid)
  return user
}
class AccountVerificationError extends Error {
  constructor(){super('Account verification failed. Sign in again.')}
}
export function validateFile(file) {
  if (!file || !file.size) throw new Error('Please select a non-empty file.')
  if (file.size > MAX_BYTES) throw new Error('Maximum file size is 10 MB.')
  if (!/\.(pdf|docx|txt|jpg|jpeg|png|webp)$/i.test(file.name)) throw new Error('Only PDF, DOCX, TXT, JPG, PNG and WEBP are supported.')
  if (file.name.length > 255 || /[\x00-\x1f\x7f/\\]/.test(file.name)) throw new Error('Invalid file name.')
}
export const normalizeEmail = value => String(value || '').trim().toLowerCase()
function checkedEmail(value) {
  const email=normalizeEmail(value)
  if(!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)||email.length>254)throw new Error('Enter a valid email address.')
  return email
}
export async function sendRecovery(client, email, origin) {
  const {error}=await client.auth.resetPasswordForEmail(checkedEmail(email),{redirectTo:origin+'/?jc_auth=reset'})
  if(error)throw new Error(authError(error))
}
export async function resendSignupCode(client,email,origin) {
  const {error}=await client.auth.resend({type:'signup',email:checkedEmail(email),options:{emailRedirectTo:origin+'/'}})
  if(error)throw new Error(authError(error))
}
export async function verifyEmailCode(client,email,code,purpose) {
  if(!['recovery','signup'].includes(purpose))throw new Error('Choose the correct verification screen.')
  const token=String(code).replace(/[\s-]/g,'')
  if(!/^\d{6,10}$/.test(token))throw new Error(purpose==='recovery'?'Enter the recovery code from your email.':'Enter the verification code from your signup email.')
  const address=checkedEmail(email)
  // Match the issued token to the exact address and intended auth flow.
  const {data,error}=await client.auth.verifyOtp({email:address,token,type:purpose==='recovery'?'recovery':'signup'})
  if(error) {
    if(error.code==='otp_expired')throw new Error('The code is invalid, already used or expired. Check the email address and use the newest '+(purpose==='recovery'?'password-reset':'signup verification')+' email. Request a new code if needed.')
    throw new Error(authError(error))
  }
  if(!data?.session||normalizeEmail(data.session.user?.email)!==address) {
    if(data?.session)await client.auth.signOut({scope:'local'})
    throw new Error('Verification could not be completed for this email. Sign in or request a new code.')
  }
  return data.session
}
export async function verifyRecoveryCode(client,email,code) {
  return verifyEmailCode(client,email,code,'recovery')
}
export async function verifySignupCode(client,email,code) {
  return verifyEmailCode(client,email,code,'signup')
}
export const MIN_PASSWORD_LENGTH = 8
export function validateNewPassword(password,confirm) {
  if(password!==confirm)throw new Error('The passwords do not match.')
  if([...password].length<MIN_PASSWORD_LENGTH||new TextEncoder().encode(password).length>72)throw new Error('Use at least 8 characters and at most 72 UTF-8 bytes.')
}
export async function setAccountPassword(client,uid,password,confirm) {
  validateNewPassword(password,confirm)
  await currentSession(client,uid)
  const {data,error}=await client.auth.updateUser({password})
  if(error)throw new Error(authError(error))
  if(data?.user?.id!==uid)throw new Error('Account verification failed. Sign in again.')
}
export function authError(error) {
  const known = {invalid_credentials:'Incorrect email or password. If you registered with Google, continue with Google, then set a JurisChron password in your account profile. Otherwise use Forgot password.',email_not_confirmed:'Your password is not the issue: verify your email before signing in.',over_email_send_rate_limit:'Too many email requests. Please try later.',over_request_rate_limit:'Too many requests. Please try later.',weak_password:'Choose a stronger password of at least 8 characters.',same_password:'Choose a different password.',otp_expired:'This verification link or code has expired. Request a new one.',signup_disabled:'New registrations are currently disabled.',unexpected_failure:'The authentication service could not complete your request. Email delivery may be unavailable; please retry later.',email_address_not_authorized:'Email delivery is not available for this address yet. If you registered with Google, sign in with Google and set a password in your account profile.',reauthentication_needed:'For security, sign out and sign in again before changing your password.',reauthentication_not_valid:'Your recent sign-in could not be verified. Sign in again.',session_not_found:'Your session expired. Sign in again.',flow_state_not_found:'This link has expired or was opened in a different browser. Enter the recovery code instead.',flow_state_expired:'This link has expired. Request a new recovery code.'}
  return known[error?.code] ?? 'Authentication could not be completed. Please retry or request a new verification email.'
}


