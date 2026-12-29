import assert from 'node:assert/strict'
import { createServer } from 'vite'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
globalThis.location = {href:'https://example.invalid/',origin:'https://example.invalid',pathname:'/'}
const h=React.createElement
const server=await createServer({configFile:false,root:process.cwd(),server:{middlewareMode:true},plugins:[(await import('@vitejs/plugin-react')).default()]})
try{
  const {default:PublicLanding}=await server.ssrLoadModule('/cloud/PublicLanding.jsx')
  const {Login}=await server.ssrLoadModule('/cloud/App.jsx')
  const html=renderToStaticMarkup(h(PublicLanding,{onSignIn(){},onRegister(){}}))
  assert.match(html,/Find clarity/);assert.match(html,/Sign in/);assert.match(html,/Create account/);assert.match(html,/href="#capabilities"/)
  assert.match(html,/Legal research/);assert.match(html,/Document analysis/)
  const props={client:{},session:null,recovery:false,callbackError:'',callbackMessage:'',leaveRecovery(){},onHome(){}}
  const login=renderToStaticMarkup(h(Login,{...props,initialMode:'login'}))
  assert.match(login,/Welcome back/);assert.match(login,/Continue with Google/);assert.match(login,/Forgot password/);assert.match(login,/Verify email \/ resend verification code/);assert.match(login,/type="email"/);assert.match(login,/autocomplete="current-password"/i);assert.match(login,/type="password"/);assert.match(login,/> *Home</)
  const reg=renderToStaticMarkup(h(Login,{...props,initialMode:'register'}))
  assert.match(reg,/Create your account/);assert.match(reg,/Confirm password/);assert.match(reg,/autocomplete="new-password"/i);assert.match(reg,/Back to sign in/)
  const rec=renderToStaticMarkup(h(Login,{...props,recovery:true,onHome:undefined}))
  assert.match(rec,/Create new password/);assert.match(rec,/Confirm password/);assert.match(rec,/Cancel and sign out/);assert.doesNotMatch(rec,/Continue with Google|> *Home</)
  console.log('PASS: landing CTA, login, registration, recovery and the original forms render correctly')
}finally{await server.close()}
