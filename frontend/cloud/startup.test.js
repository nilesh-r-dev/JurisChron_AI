import test from 'node:test'
import assert from 'node:assert/strict'
import { resolveAuthConfig, verifiedProfile } from './client.js'
import publicConfig from './publicAuthConfig.js'

test('sign-in config does not wait for a sleeping backend',async()=>{
  const old=globalThis.fetch;let backendRequested=false
  let finish
  try{
    globalThis.fetch=async(url,opts)=>{
      if(url==='/api/auth/config'){backendRequested=true;return new Promise(resolve=>{finish=resolve})}
      assert.equal(url,publicConfig.url+'/auth/v1/settings')
      assert.match(opts.headers.apikey,/^sb_publishable_/)
      assert.equal(opts.credentials,'omit')
      return Response.json({external:{google:true}})
    }
    const result=await resolveAuthConfig()
    assert.equal(backendRequested,true)
    assert.equal(result.url,publicConfig.url)
    assert.equal(result.publishable_key,publicConfig.publishable_key)
  }finally{finish?.(new Response('',{status:503}));globalThis.fetch=old}
})

test('invalid public key falls back to verified live config',async()=>{
  const old=globalThis.fetch
  try{
    globalThis.fetch=async(url)=>url==='/api/auth/config'
      ? Response.json({...publicConfig,publishable_key:'sb_publishable_fixture_123456789'})
      : new Response('',{status:401})
    const result=await resolveAuthConfig()
    assert.equal(result.publishable_key,'sb_publishable_fixture_123456789')
  }finally{globalThis.fetch=old}
})

test('refuses wrong project or secret key when public configuration fails',async()=>{
  const old=globalThis.fetch
  try{
    for(const config of [{...publicConfig,url:'https://wrong.example.com'},{...publicConfig,publishable_key:'sb_secret_not_for_browser'}]){
      globalThis.fetch=async(url)=>url==='/api/auth/config'?Response.json(config):new Response('',{status:401})
      await assert.rejects(resolveAuthConfig(),/temporarily unavailable/)
    }
  }finally{globalThis.fetch=old}
})

test('verified profile opens without Render: same bearer, confirmed user and fixed active-session RPC',async()=>{
  const old=globalThis.fetch
  const session={user:{id:'fixture'},access_token:'fixture-token'}
  const client={auth:{getSession:async()=>({data:{session}})}}
  const paths=[]
  try{
    globalThis.fetch=async(url,opts)=>{
      paths.push(url)
      assert.equal(opts.headers.Authorization,'Bearer fixture-token')
      assert.equal(opts.cache,'no-store')
      assert.equal(opts.credentials,'omit')
      if(url.endsWith('/auth/v1/user'))return Response.json({id:'fixture',email:'fixture@example.invalid',email_confirmed_at:'2026-12-01'})
      assert.equal(url,publicConfig.url+'/rest/v1/rpc/jc_get_profile')
      assert.equal(opts.body,'{}')
      return Response.json({name:'Fixture',role:'member'})
    }
    assert.deepEqual(await verifiedProfile(client,'fixture',publicConfig.publishable_key),{id:'fixture',email:'fixture@example.invalid',profile:{name:'Fixture',role:'member'}})
    assert.equal(paths.length,2)
    assert.ok(paths.every(path=>path.startsWith(publicConfig.url)))
  }finally{globalThis.fetch=old}
})
test('direct profile refuses wrong account, unverified email and explicit access denial',async()=>{
  const old=globalThis.fetch
  const client={auth:{getSession:async()=>({data:{session:{user:{id:'fixture'},access_token:'fixture-token'}}})}}
  try{
    for(const response of [
      ()=>Response.json({id:'other',email:'fixture@example.invalid',email_confirmed_at:'yes'}),
      ()=>Response.json({id:'fixture',email:'fixture@example.invalid'}),
      ()=>new Response('',{status:403})
    ]){
      let calls=0;globalThis.fetch=async()=>{calls++;return response()}
      await assert.rejects(verifiedProfile(client,'fixture',publicConfig.publishable_key),/Account verification failed/)
      assert.equal(calls,1)
    }
  }finally{globalThis.fetch=old}
})
test('network failure falls back to the existing authenticated backend',async()=>{
  const old=globalThis.fetch
  const client={auth:{getSession:async()=>({data:{session:{user:{id:'fixture'},access_token:'fixture-token'}}})}}
  try{
    globalThis.fetch=async(url,opts)=>{
      if(url.startsWith(publicConfig.url))throw Error('network')
      assert.equal(url,'/api/auth/status')
      assert.equal(opts.headers.get('Authorization'),'Bearer fixture-token')
      return Response.json({user:{id:'fixture',email:'fixture@example.invalid',profile:null}})
    }
    assert.equal((await verifiedProfile(client,'fixture',publicConfig.publishable_key)).profile,null)
  }finally{globalThis.fetch=old}
})

test('profile RPC denial and account switch never open a protected workspace',async()=>{
  const old=globalThis.fetch
  const session={user:{id:'fixture'},access_token:'fixture-token'}
  let active=session
  const client={auth:{getSession:async()=>({data:{session:active}})}}
  try{
    globalThis.fetch=async(url)=>{
      if(url.endsWith('/auth/v1/user'))return Response.json({id:'fixture',email:'fixture@example.invalid',email_confirmed_at:'yes'})
      assert.equal(url,publicConfig.url+'/rest/v1/rpc/jc_get_profile')
      return new Response('',{status:403})
    }
    await assert.rejects(verifiedProfile(client,'fixture',publicConfig.publishable_key),/Account verification failed/)
    globalThis.fetch=async(url)=>{
      if(url.endsWith('/auth/v1/user'))return Response.json({id:'fixture',email:'fixture@example.invalid',email_confirmed_at:'yes'})
      active={...session,user:{id:'other'}}
      return Response.json({name:'Fixture'})
    }
    await assert.rejects(verifiedProfile(client,'fixture',publicConfig.publishable_key),/session changed/)
  }finally{globalThis.fetch=old}
})
