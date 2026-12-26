import { createClient } from '@supabase/supabase-js'
const PROJECT = 'https://loxpzgmgbuigwgkmpatx.supabase.co'
const clientKeys = new WeakMap()
const MAX_BYTES = 10 * 1024 * 1024
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
export function idPath(value) {
  if (typeof value !== 'string' || !UUID.test(value)) throw new Error('Invalid record identifier.')
  return encodeURIComponent(value)
}
export async function request(path, { session, method = 'GET', json, file, download = false } = {}) {
  // No caller-provided origin and no credentials in URLs.
  if (!path.startsWith('/api/') || path.startsWith('//')) throw new Error('Invalid API path.')
  const headers = new Headers({ Accept: download ? 'application/octet-stream' : 'application/json' })
  if (session?.access_token) headers.set('Authorization', 'Bearer ' + session.access_token)
  if (json !== undefined) headers.set('Content-Type', 'application/json')
  if (file) headers.set('Content-Type', 'application/octet-stream')
  let r
  try {
    r = await fetch(path, { method, headers, body: file ?? (json === undefined ? undefined : JSON.stringify(json)), cache: 'no-store', credentials: 'omit', redirect: 'error', signal: AbortSignal.timeout(115000) })
  } catch { throw new Error('Unable to reach the cloud backend. The free service may be waking up; retry shortly.') }
  if (!r.ok) {
    const errors = {401:'Your session is no longer valid. Sign out and sign in again.',403:'This record is not available to your account.',404:'The requested record was not found.',409:'The workspace limit was reached or the file could not be stored.',413:'The file is too large.',415:'Only PDF, DOCX and TXT are supported.',422:'Please check your input or file format.',429:'Too many requests. Wait briefly before retrying.'}
    throw new Error(errors[r.status] ?? 'The cloud service is temporarily unavailable. Please retry.')
  }
  if (download) {
    if (!r.headers.get('content-type')?.startsWith('application/octet-stream')) throw new Error('Unexpected download response.')
    return r.blob()
  }
  if (!r.headers.get('content-type')?.includes('application/json')) throw new Error('Unexpected server response.')
  return r.json()
}
export async function cloudClient() {
  const config = await request('/api/auth/config')
  if (config.configured !== true || config.provider !== 'supabase' || config.url !== PROJECT || !/^sb_publishable_[A-Za-z0-9_-]{10,250}$/.test(config.publishable_key)) throw new Error('Cloud authentication is not configured.')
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
  if (settings.external?.google !== true) throw new Error('Google sign-in is not enabled on the cloud server yet. Please use email registration once email delivery is configured.')
  const {error} = await client.auth.signInWithOAuth({provider:'google',options:{redirectTo:origin+'/',queryParams:{prompt:'select_account'}}})
  if (error) throw new Error(authError(error))
}
export async function currentSession(client, uid) {
  const {data,error} = await client.auth.getSession()
  if(error || !data.session || data.session.user.id !== uid) throw new Error('Your session changed. Please sign in again.')
  return data.session
}
export function validateFile(file) {
  if (!file || !file.size) throw new Error('Please select a non-empty file.')
  if (file.size > MAX_BYTES) throw new Error('Maximum file size is 10 MB.')
  if (!/\.(pdf|docx|txt)$/i.test(file.name)) throw new Error('Only PDF, DOCX and TXT are supported.')
  if (file.name.length > 255 || /[\x00-\x1f\x7f/\\]/.test(file.name)) throw new Error('Invalid file name.')
}
export function authError(error) {
  const known = {invalid_credentials:'Incorrect email or password. If you registered with Google, use Continue with Google. To set or reset a JurisChron password, choose Forgot password.',email_not_confirmed:'Verify your email before signing in.',over_email_send_rate_limit:'Too many email requests. Please try later.',over_request_rate_limit:'Too many requests. Please try later.',weak_password:'Choose a stronger password of at least 15 characters.',same_password:'Choose a different password.',otp_expired:'This verification link or code has expired. Request a new one.',signup_disabled:'New registrations are currently disabled.',unexpected_failure:'The authentication service could not complete your request. Email delivery may be unavailable; please retry later.',email_address_not_authorized:'Email delivery is not configured for this address.'}
  return known[error?.code] ?? 'Authentication could not be completed. Please retry or request a new verification email.'
}
