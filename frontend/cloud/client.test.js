import test from 'node:test'
import assert from 'node:assert/strict'
import { idPath, validateFile, request, currentSession, authError } from './client.js'
test('IDs and supported file types',()=>{
 assert.throws(()=>idPath('../private'))
 assert.equal(idPath('00000000-0000-4000-8000-000000000a01'),'00000000-0000-4000-8000-000000000a01')
 validateFile({name:'case.pdf',size:100})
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
 assert.equal(authError({code:'invalid_credentials',message:'private details'}),'Incorrect email or password.')
 assert.ok(!authError({message:'private details'}).includes('private details'))
})
