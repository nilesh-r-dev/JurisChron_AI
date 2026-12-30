import assert from 'node:assert/strict';
import {createServer} from 'vite';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {MemoryRouter} from 'react-router-dom';
const h=React.createElement;
const stored={};
globalThis.localStorage={getItem:key=>stored[key]??null,setItem:(key,value)=>{stored[key]=value}};
globalThis.location={href:'https://example.invalid/',origin:'https://example.invalid',pathname:'/'};
const mock={
  name:'language-test-mocks',enforce:'pre',
  resolveId(id,importer){
    if(importer?.includes('/src/')&&id.endsWith('/AuthGate'))return '\0account';
    if(importer?.includes('/src/')&&id.endsWith('/useWorkspaceApi'))return '\0api';
    if(importer?.includes('/src/')&&id.endsWith('/MemberCaseActions'))return '\0doctools';
  },
  load(id){
    if(id==='\0account')return 'export function AccountControl(){return null} export function useWorkspaceAccountActions(){return {user:{email:"fixture@example.invalid",profile:{name:"Fixture User"}},openProfile(){},logout(){}}}';
    if(id==='\0api')return 'export function useWorkspaceApi(){return async()=>({})} export function useMemberWorkspace(){return true}';
    if(id==='\0doctools')return 'export function MemberCaseActions(){return null} export function MemberDocumentManager(){return null}';
  }
};
const server=await createServer({configFile:false,root:process.cwd(),server:{middlewareMode:true},plugins:[mock,(await import('@vitejs/plugin-react')).default()]});
try{
 const {setLanguage}=await server.ssrLoadModule('/src/i18n/languageStore.js');
 const {default:Landing}=await server.ssrLoadModule('/cloud/PublicLanding.jsx');
 const {Login}=await server.ssrLoadModule('/cloud/App.jsx');
 const {default:Layout}=await server.ssrLoadModule('/src/layouts/MainLayout.jsx');
 const {ThemeProvider}=await server.ssrLoadModule('/src/context/ThemeContext.jsx');
 const {ChatProvider}=await server.ssrLoadModule('/src/context/ChatContext.jsx');
 const {default:SourceCitation}=await server.ssrLoadModule('/src/components/SourceCitation.jsx');
 const caseId='00000000-0000-4000-8000-000000000001';
 const ui={cloud:true,learningOwner:true,aiProvider:'groq',privateAiAllowed:false,
  menuOpen:false,sessions:[{session_id:caseId,title:'Actual saved conversation'}],cases:[{case_id:caseId,case_number:'Sample case 2026'}],
  active:null,caseId:'',messages:[],pending:'',question:'My typed question',busy:false,waiting:false,pageTitle:'JurisChron AI',chatPage:true};
 const props={client:{},session:null,recovery:false,callbackError:'',callbackMessage:'',leaveRecovery(){},onHome(){},initialMode:'login'};
 const render=Page=>renderToStaticMarkup(h(MemoryRouter,{},h(ThemeProvider,{},h(ChatProvider,{value:ui},h(Layout,{ui},h(Page,{ui,cloudApi:async()=>({})}))))));
 const pages={
  Chat:['Ask AI','AI ला विचारा','AI से पूछें'],
  Cases:['Saved cases','जतन केलेली प्रकरणे','सहेजे गए मामले'],
  Dashboard:['Your legal workspace','तुमचे कायदेविषयक कार्यक्षेत्र','आपका कानूनी कार्यक्षेत्र'],
  Documents:['Documents','कागदपत्रे','दस्तावेज़'],
  Timeline:['Case Timeline','प्रकरणाचा कालक्रम','मामले की समयरेखा'],
  LegalResearch:['Legal Research','कायदेविषयक संशोधन','कानूनी शोध'],
  Analytics:['Analytics','विश्लेषण','विश्लेषण'],
  Settings:['Interface language','इंटरफेसची भाषा','इंटरफ़ेस की भाषा'],
  LearningStudio:['Learning Studio','अध्ययन केंद्र','अध्ययन केंद्र']
 };
 const modules={};for(const page of Object.keys(pages))modules[page]=(await server.ssrLoadModule('/src/pages/'+page+'.jsx')).default;
 for(const [index,lang] of ['en','mr','hi'].entries()){
   setLanguage(lang);
   const landing=renderToStaticMarkup(h(Landing,{onSignIn(){},onRegister(){}}));
   assert.ok(landing.includes(['Sign in','लॉग इन करा','लॉग इन करें'][index]),lang+' landing');
   assert.match(landing,new RegExp('value="'+lang+'"[^>]*selected=""'));
   const login=renderToStaticMarkup(h(Login,props));
   assert.ok(login.includes(['Welcome back','पुन्हा स्वागत आहे','फिर से स्वागत है'][index]),lang+' login');
   assert.match(login,/type="email"/);
   for(const [name,checks] of Object.entries(pages)){
     const markup=render(modules[name]);
     assert.ok(markup.includes(checks[index]),lang+' '+name);
     assert.ok(markup.includes('Actual saved conversation'),lang+' history unchanged');
     if(name==='Chat'){assert.ok(markup.includes('My typed question'));assert.ok(markup.includes('Sample case 2026'))}
     if(name==='Settings'){assert.match(markup,new RegExp('(?=[^>]*value="'+lang+'")(?=[^>]*checked="")[^>]*>'));assert.ok(markup.includes('Fixture User'))}
   }
   const source=renderToStaticMarkup(h(SourceCitation,{sources:[{filename:'original.pdf',citation_id:'S1',text:'Original source wording, Article 21.'}]}));
   assert.match(source,/original\.pdf/);assert.match(source,/Original source wording, Article 21\./);
 }
 console.log('PASS: All nine workspace pages, landing, login, language selection and unchanged source text render in English, Marathi and Hindi.');
}finally{await server.close()}
