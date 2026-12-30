import test from 'node:test'
import assert from 'node:assert/strict'
import { idPath, validateFile, request, currentSession, authError, startGoogleSignIn, normalizeEmail, sendRecovery, verifyRecoveryCode, resendSignupCode, verifySignupCode, verifyEmailCode, setAccountPassword, MIN_PASSWORD_LENGTH, validateNewPassword } from './client.js'
test('IDs and supported file types',()=>{
 assert.throws(()=>idPath('../private'))
 assert.equal(idPath('00000000-0000-4000-8000-000000000a01'),'00000000-0000-4000-8000-000000000a01')
 validateFile({name:'case.pdf',size:100})
 for(const name of ['photo.JPG','photo.jpeg','scan.png','photo.webp']) validateFile({name,size:100})
 assert.throws(()=>validateFile({name:'unsafe.svg',size:5}))
 assert.throws(()=>validateFile({name:'bad.exe',size:1}))
 assert.throws(()=>validateFile({name:'oversized.pdf',size:10*1024*1024+1}))
 assert.throws(()=>validateFile({name:'a/b.txt',size:4}))
})
test('session bound to expected account',async()=>{
 const s={user:{id:'a'},access_token:'fixture'}
 assert.equal(await currentSession({auth:{getSession:async()=>({data:{session:s}})}},'a'),s)
 await assert.rejects(currentSession({auth:{getSession:async()=>({data:{session:s}})}},'b'))
})
test('API sends bearer, never credentials in URLs, rejects anonymous',async()=>{
 const old=globalThis.fetch
 try{
  globalThis.fetch=async(path,opts)=>{
   assert.equal(path,'/api/member/cases');assert.equal(opts.headers.get('Authorization'),'Bearer fixture');assert.equal(opts.cache,'no-store');assert.equal(opts.credentials,'omit');assert.equal(opts.redirect,'error');
   return Response.json({cases:[]})
  }
  assert.deepEqual(await request('/api/member/cases',{session:{access_token:'fixture'}}),{cases:[]})
  globalThis.fetch=async()=>new Response('',{status:401})
  await assert.rejects(request('/api/member/cases'),/session is no longer valid/)
  await assert.rejects(request('https://example.invalid'),/Invalid API path/)
 }finally{globalThis.fetch=old}
})
test('authentication errors are sanitized',()=>{
 assert.equal(authError({code:'invalid_credentials',message:'private details'}),'Incorrect email or password. If you registered with Google, continue with Google, then set a JurisChron password in your account profile. Otherwise use Forgot password.')
 assert.ok(!authError({message:'private details'}).includes('private details'))
})

test('Google checks public provider settings and uses only the official OAuth flow',async()=>{
 const old=globalThis.fetch; let enabled=false,calls=0
 const client={auth:{signInWithOAuth:async(args)=>{calls++;assert.deepEqual(args,{provider:'google',options:{redirectTo:'https://jurischron-ai.vercel.app/',queryParams:{prompt:'select_account'}}});return {error:null}}}}
 try{
  globalThis.fetch=async(url,opts)=>{assert.equal(url,'https://loxpzgmgbuigwgkmpatx.supabase.co/auth/v1/settings');assert.equal(opts.headers.apikey,'fixture');assert.equal(opts.credentials,'omit');return Response.json({external:{google:enabled}})}
  await assert.rejects(startGoogleSignIn(client,'https://jurischron-ai.vercel.app','fixture'),/not enabled/);assert.equal(calls,0)
  enabled=true;await startGoogleSignIn(client,'https://jurischron-ai.vercel.app','fixture');assert.equal(calls,1)
  globalThis.fetch=async()=>new Response('',{status:503});await assert.rejects(startGoogleSignIn(client,'https://jurischron-ai.vercel.app','fixture'),/could not be checked/);assert.equal(calls,1)
 }finally{globalThis.fetch=old}
})

test('normalized email and recovery code use the official same account recovery type',async()=>{
 const session={user:{id:'a',email:'owner@example.invalid'},access_token:'fixture'}
 const calls=[]
 const c={auth:{resetPasswordForEmail:async(...args)=>{calls.push(args);return {error:null}},verifyOtp:async(args)=>{calls.push(args);return {data:{session},error:null}}}}
 assert.equal(normalizeEmail(' Owner@Example.invalid '),'owner@example.invalid')
 await sendRecovery(c,' Owner@Example.invalid ','https://jurischron-ai.vercel.app')
 assert.deepEqual(calls[0],['owner@example.invalid',{redirectTo:'https://jurischron-ai.vercel.app/?jc_auth=reset'}])
 await assert.rejects(verifyRecoveryCode(c,'owner@example.invalid','wrong'),/recovery code/)
 assert.equal(await verifyRecoveryCode(c,'owner@example.invalid','123456'),session)
 assert.deepEqual(calls[1],{email:'owner@example.invalid',token:'123456',type:'recovery'})
})
test('Google user can set a password on the same verified account, no new account',async()=>{
 const session={user:{id:'a'},access_token:'fixture'}
 let calls=0
 const c={auth:{getSession:async()=>({data:{session}}),updateUser:async(parameters)=>{calls++;assert.deepEqual(parameters,{password:'a-long-fixture-password'});return {data:{user:{id:'a'}},error:null}}}}
 await assert.rejects(setAccountPassword(c,'b','a-long-fixture-password','a-long-fixture-password'),/session changed/)
 await assert.rejects(setAccountPassword(c,'a','short','short'),/8 characters/)
 await assert.rejects(setAccountPassword(c,'a','a-long-fixture-password','different'),/do not match/)
 await setAccountPassword(c,'a','a-long-fixture-password','a-long-fixture-password')
 assert.equal(calls,1)
})


test('signup resend and verification use the signup flow, not password reset',async()=>{
 const session={user:{id:'new-account',email:'new@example.invalid'},access_token:'fixture'}
 const calls=[]
 const client={auth:{resend:async(args)=>{calls.push(args);return {error:null}},verifyOtp:async(args)=>{calls.push(args);return {data:{session},error:null}}}}
 await resendSignupCode(client,' NEW@example.invalid ','https://jurischron-ai.vercel.app')
 assert.deepEqual(calls[0],{type:'signup',email:'new@example.invalid',options:{emailRedirectTo:'https://jurischron-ai.vercel.app/'}})
 assert.equal(await verifySignupCode(client,' NEW@example.invalid ','123 456'),session)
 assert.deepEqual(calls[1],{email:'new@example.invalid',token:'123456',type:'signup'})
 await assert.rejects(verifyEmailCode(client,'new@example.invalid','123456','magiclink'),/correct verification screen/)
 await assert.rejects(resendSignupCode(client,'bad','https://jurischron-ai.vercel.app'),/valid email/)
})
test('expired or invalid code gives actionable instructions, no secret details',async()=>{
 const client={auth:{verifyOtp:async()=>({error:{code:'otp_expired',message:'secret fixture'}})}}
 await assert.rejects(verifySignupCode(client,'new@example.invalid','123456'),/newest signup verification email/)
 await assert.rejects(verifyRecoveryCode(client,'new@example.invalid','123456'),/newest password-reset email/)
})
test('a mismatched verified email is rejected and unintended session removed',async()=>{
 let signedOut=false
 const client={auth:{verifyOtp:async()=>({data:{session:{user:{email:'other@example.invalid'}}},error:null}),signOut:async()=>{signedOut=true;return {error:null}}}}
 await assert.rejects(verifySignupCode(client,'new@example.invalid','123456'),/could not be completed for this email/)
 assert.equal(signedOut,true)
})

test('new password policy accepts eight or more characters, preserves bcrypt byte limit and confirmation',async()=>{
 assert.equal(MIN_PASSWORD_LENGTH,8)
 for(const p of ['Ab3!xyz','😀😀😀😀']) assert.throws(()=>validateNewPassword(p,p),/8 characters/)
 for(const p of ['Ab3!xyzQ','a-long-fixture-password','é'.repeat(8),'x'.repeat(72)]) assert.doesNotThrow(()=>validateNewPassword(p,p))
 assert.throws(()=>validateNewPassword('x'.repeat(73),'x'.repeat(73)),/72 UTF-8 bytes/)
 assert.throws(()=>validateNewPassword('é'.repeat(37),'é'.repeat(37)),/72 UTF-8 bytes/)
 assert.throws(()=>validateNewPassword('Ab3!xyzQ','different'),/do not match/)
 const session={user:{id:'a'},access_token:'fixture'}
 const calls=[]
 const c={auth:{getSession:async()=>({data:{session}}),updateUser:async(params)=>{calls.push(params);return {data:{user:{id:'a'}},error:null}}}}
 await assert.rejects(setAccountPassword(c,'a','Ab3!xyz','Ab3!xyz'),/8 characters/)
 assert.equal(calls.length,0)
 await setAccountPassword(c,'a','Ab3!xyzQ','Ab3!xyzQ')
 assert.deepEqual(calls,[{password:'Ab3!xyzQ'}])
 assert.match(authError({code:'weak_password'}),/8 characters/)
})

test('upload conflicts distinguish known quota and storage errors without echoing raw server text',async()=>{
 const old=globalThis.fetch
 try{
  for(const [detail,pattern] of [
   ['Document quota reached',/Document limit reached/],
   ['Case quota reached',/Case limit reached/],
   ['Storage rejected the file or it already exists',/file could not be stored/],
   ['secret database details',/workspace limit was reached or the file could not be stored/],
  ]){
   globalThis.fetch=async()=>Response.json({detail},{status:409})
   await assert.rejects(request('/api/member/cases',{session:{access_token:'fixture'}}),error=>pattern.test(error.message)&&!error.message.includes('secret database details'))
  }
  globalThis.fetch=async()=>new Response('not JSON',{status:409})
  await assert.rejects(request('/api/member/cases'),/workspace limit was reached/)
 }finally{globalThis.fetch=old}
})

test('readiness shares one cold-start retry across concurrent requests and does not keep polling',async()=>{
 const {createBackendReadiness,ApiRequestError}=await import('./client.js')
 let calls=0,clock=0,delays=0
 const state=createBackendReadiness(async()=>{
   calls++;if(calls===1)throw new ApiRequestError('starting',503,true);return {configured:true}
 },{now:()=>clock,pause:async()=>{delays++},ttl:45})
 await Promise.all([state.ensure(),state.ensure(),state.ensure()])
 assert.equal(calls,2);assert.equal(delays,1)
 await state.ensure();assert.equal(calls,2)
 clock=46;await state.ensure();assert.equal(calls,3)
 state.invalidate();await state.ensure();assert.equal(calls,4)
})
test('bounded readiness refuses to send requests after persistent failure or invalid config',async()=>{
 const {createBackendReadiness,ApiRequestError}=await import('./client.js')
 let calls=0
 const unavailable=createBackendReadiness(async()=>{calls++;throw new ApiRequestError('cold',504,true)},{pause:async()=>{},attempts:3})
 await assert.rejects(unavailable.ensure(),/has not been sent/);assert.equal(calls,3)
 const invalid=createBackendReadiness(async()=>{calls++;throw new Error('Invalid config')},{pause:async()=>{},attempts:3})
 await assert.rejects(invalid.ensure(),/has not been sent/);assert.equal(calls,4)
})
test('gateway failures are retryable; chat limits and authentication are not; no raw error is exposed',async()=>{
 const old=globalThis.fetch
 try{
  for(const status of [500,502,503,504]){
    globalThis.fetch=async()=>new Response('secret diagnostics',{status})
    await assert.rejects(request('/api/member/chat/sessions'),e=>e.retryable&&e.status===status&&!e.message.includes('secret'))
  }
  globalThis.fetch=async()=>Response.json({detail:'A response is already being generated'},{status:409})
  await assert.rejects(request('/api/member/chat/sessions'),e=>!e.retryable&&/previous answer/.test(e.message))
  globalThis.fetch=async()=>Response.json({detail:'Daily chat limit reached'},{status:429})
  await assert.rejects(request('/api/member/chat/sessions'),e=>!e.retryable&&/Daily question limit/.test(e.message))
 }finally{globalThis.fetch=old}
})

test('Learning Studio quota conflicts identify private entry or database storage limit',async()=>{
 const old=globalThis.fetch
 try{
  for(const [detail,expected] of [
   ['Learning Studio item limit reached.',/500 private documents and teaching entries/],
   ['Cloud database storage limit reached.',/database has reached its storage safety limit/],
  ]){
   globalThis.fetch=async()=>Response.json({detail},{status:409})
   await assert.rejects(request('/api/learning/documents?filename=fixture.txt',{method:'POST',file:new Blob(['fixture'])}),error=>error.status===409&&expected.test(error.message))
  }
 }finally{globalThis.fetch=old}
})
