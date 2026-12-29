import test from 'node:test'
import assert from 'node:assert/strict'
import { resolveAuthConfig } from './client.js'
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
