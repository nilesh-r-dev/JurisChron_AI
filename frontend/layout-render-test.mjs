import assert from 'node:assert/strict';
import {createServer} from 'vite';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {MemoryRouter} from 'react-router-dom';
const h=React.createElement;
const fake={
  name:'layout-test-mocks',enforce:'pre',
  resolveId(id){if(id.endsWith('/AuthGate'))return '\0account';if(id.endsWith('/useWorkspaceApi'))return '\0api';},
  load(id){
    if(id==='\0account')return 'export function AccountControl(){return null} export function useWorkspaceAccountActions(){return {user:{email:"fixture@example.invalid",profile:{name:"Fixture"}},openProfile(){},logout(){}}}';
    if(id==='\0api')return 'export function useWorkspaceApi(){return async()=>({})} export function useMemberWorkspace(){return true}';
  }
};
const server=await createServer({configFile:false, server:{middlewareMode:true}, plugins:[fake,(await import('@vitejs/plugin-react')).default()]});
try{
  const {default:MainLayout}=await server.ssrLoadModule('/src/layouts/MainLayout.jsx');
  const {default:Settings}=await server.ssrLoadModule('/src/pages/Settings.jsx');
  const {default:Chat}=await server.ssrLoadModule('/src/pages/Chat.jsx');
  const {ThemeProvider}=await server.ssrLoadModule('/src/context/ThemeContext.jsx');
  const {ChatProvider}=await server.ssrLoadModule('/src/context/ChatContext.jsx');
  let storage={};
  global.localStorage={getItem:k=>storage[k]??null,setItem:(k,v)=>{storage[k]=v}};
  const ui={cloud:true, learningOwner:false, aiProvider:'groq', privateAiAllowed:false,menuOpen:false, sessions:[], cases:[],active:null,caseId:'',messages:[],pending:'',question:'',busy:false,waiting:false,pageTitle:'Workspace',chatPage:true};
  const render=(Page)=>renderToStaticMarkup(h(MemoryRouter,{},h(ThemeProvider,{},h(ChatProvider,{value:ui},h(MainLayout,{ui},h(Page,{ui}))))));
  let html=render(Settings);
  assert.match(html,/Workspace layout/);
  assert.equal((html.match(/type="range"/g)||[]).length,6);
  assert.match(html,/Reset layout/);assert.match(html,/User profile/);assert.match(html,/Log out/);
  assert.match(html,/aria-label="Resize sidebar"/);assert.match(html,/aria-label="Resize navigation and chat history"/);
  assert.match(html,/--jc-sidebar-width:266px/);assert.match(html,/--jc-chat-width:850px/);
  assert.match(html,/aria-label="Hide sidebar"/);
  assert.doesNotMatch(html,/Learning Studio/);
  html=render(Chat);
  assert.match(html,/aria-label="Resize chat width"/);assert.match(html,/aria-label="Resize message input"/);
  assert.match(html,/aria-label="Your question"/);assert.match(html,/Ask AI/);assert.match(html,/Search sources/);
  storage['jc-workspace-layout-v2']=JSON.stringify({sidebarWidth:320,chatWidth:900,sidebarHidden:true,composerHeight:180,pageWidth:1800,messageFont:20});
  html=render(Chat);
  assert.match(html,/jc-sidebar-hidden/);assert.match(html,/aria-label="Show sidebar"/);assert.match(html,/--jc-chat-width:900px/);assert.match(html,/--jc-composer-height:180px/);assert.match(html,/--jc-page-width:1800px/);assert.match(html,/--jc-message-font:20px/);
  console.log('PASS: shared layout, chat and settings render; preferences rehydrate, controls and account visibility preserved');
} finally {await server.close()}
