import { t, uiMessage, useLanguage } from "../i18n/language.jsx";
import {useEffect,useState,useRef} from 'react';
import {Lock, BookOpen, UploadCloud, MessageSquare, Database, ShieldCheck, LogOut, Search, Trash2, ChevronLeft, ChevronRight, Check, FileText} from 'lucide-react';
import './LearningStudio.css';

const API='/api/learning';
const labels={draft:'Awaiting review',private:'Approved · private',published:'Available to normal chat'};
async function desktopRequest(token,path,method='GET',data){
  const headers={'X-Learning-Token':token};
  if(data && !(data instanceof FormData)) headers['Content-Type']='application/json';
  const result=await fetch(API+path,{method,headers,body:data ? (data instanceof FormData?data:JSON.stringify(data)):undefined,cache:'no-store'});
  let body;
  try{body=await result.json();}catch{throw new Error('Learning Studio backend is unavailable.');}
  if(!result.ok)throw new Error(typeof body.detail==='string'?body.detail:'Request failed.');
  return body;
}
export default function LearningStudio({cloudApi}={}){
  useLanguage();
  const cloud=typeof cloudApi==='function';
  const request=cloud?(_token,path,method='GET',data)=>cloudApi('/learning'+path,method,data):desktopRequest;
  const [token,setToken]=useState('');
  const [authenticated,setAuthenticated]=useState(false);
  // JC_WEBSITE_LEARNING_V1
  const [webUrl,setWebUrl]=useState('');
  const [webPages,setWebPages]=useState(4);
  const [webPermission,setWebPermission]=useState(false);
  const [webResult,setWebResult]=useState(null);
  const [tab,setTab]=useState('teach');
  const [library,setLibrary]=useState({documents:[],lessons:[]});
  const [chat,setChat]=useState([]);
  const [question,setQuestion]=useState('');
  const [lesson,setLesson]=useState({question:'',answer:'',source_note:''});
  const [files,setFiles]=useState([]); // JC_BATCH_UPLOAD_V2
  const [preview,setPreview]=useState(null);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [notice,setNotice]=useState('');
  const alive=useRef(true); const running=useRef(false); const fileInput=useRef(null);
  useEffect(()=>{alive.current=true;return()=>{alive.current=false;};},[]);
  async function run(fn){
    if(running.current)return;
    running.current=true;setBusy(true);setError('');setNotice('');
    try{await fn();}catch(e){if(alive.current)setError(e.message);}
    finally{running.current=false;if(alive.current)setBusy(false);}
  }
  async function refresh(){const data=await request(token,'/library');if(alive.current)setLibrary(data);}
  function login(e){e.preventDefault();run(async()=>{await request(token,'/health');await refresh();setAuthenticated(true);});}
  function logout(){setWebUrl('');setWebPermission(false);setWebResult(null);setAuthenticated(false);setToken('');setLibrary({documents:[],lessons:[]});setChat([]);setQuestion('');setLesson({question:'',answer:'',source_note:''});setFiles([]);setPreview(null);setError('');setNotice('');}
  function ask(e){e.preventDefault();const q=question.trim();if(!q)return;run(async()=>{const answer=await request(token,'/chat','POST',{question:q});setChat(list=>[...list,{question:q,...answer}]);setQuestion('');});}
  function saveLesson(e){e.preventDefault();run(async()=>{await request(token,'/lessons','POST',lesson);setLesson({question:'',answer:'',source_note:''});await refresh();setNotice(cloud?'Teaching entry saved and ready to use in your private chat.':'Teaching entry saved as a draft. Review it before publishing.');});}
  function selectFiles(e){
    const chosen=Array.from(e.target.files||[]);
    setError('');setNotice('');
    if(chosen.length>20){
      setFiles([]);e.target.value='';
      setError('Choose a maximum of 20 files per batch.');
      return;
    }
    setFiles(chosen);
  }
  function ingest(e){
    e.preventDefault();
    if(!files.length)return;
    run(async()=>{
      const failed=[], messages=[], warnings=[];
      let saved=0, duplicates=0;
      for(let i=0;i<files.length;i++){
        const file=files[i];
        setNotice('Processing '+(i+1)+' of '+files.length+': '+file.name);
        try{
          if(file.size===0||file.size>(cloud?4:32)*1024*1024){
            throw new Error('File must be non-empty and no larger than '+(cloud?4:32)+' MiB.');
          }
          const form=new FormData();
          form.append('file',file);
          const r=await request(token,'/documents','POST',form);
          if(r.duplicate)duplicates++;else saved++;
          if(r.warnings?.length)warnings.push(file.name+': '+r.warnings.join(' '));
        }catch(err){
          failed.push(file);
          messages.push(file.name+': '+uiMessage(err.message==='Failed to fetch'
            ?'Connection lost. Keep both local servers running and retry.'
            :err.message));
        }
      }
      setFiles(failed);
      if(fileInput.current)fileInput.current.value='';
      try{await refresh();}
      catch(err){messages.push('Could not refresh the library. Please try again.');}
      setNotice(saved+(cloud?' indexed for private chat; ':' saved as drafts; ')+duplicates+' already in library; '+failed.length+' failed.'
        +(warnings.length?'\n'+warnings.join('\n'):''));
      if(messages.length)setError(messages.join('\n'));
    });
  }
  function importWebsite(e){
    e.preventDefault();if(!webPermission||!webUrl.trim())return;
    run(async()=>{
      setWebResult(null);
      setNotice('Exploring the website. This may take up to 90 seconds; keep this page open.');
      const result=await request(token,'/website-import','POST',{url:webUrl.trim(),max_pages:webPages,permission:webPermission});
      setWebResult(result);
      await refresh();
      setNotice(result.saved?'Website passages saved as drafts. Review and publish in Knowledge library.':'No new website passages saved. See the results below.');
    });
  }
  function change(kind,item,state,replace=false){
    if(state==='published'&&!window.confirm(t("Make this reviewed content available to normal chat users? Remove private details first.")))return;
    if(replace&&!window.confirm(t("Supersede the earlier published answer? The old answer will remain in private review.")))return;
    run(async()=>{await request(token,'/library/'+kind+'/'+item.id,'PATCH',{state,confirm:state==='published',replace_existing:replace});setPreview(null);await refresh();setNotice('Knowledge status updated.');});
  }
  function remove(kind,item){if(!window.confirm(t("Delete this entry from the active learning database?")))return;run(async()=>{await request(token,'/library/'+kind+'/'+item.id,'DELETE');setPreview(null);await refresh();setNotice('Entry deleted.');});}
  function inspect(item,offset=0){run(async()=>setPreview(await request(token,'/documents/'+item.id+'/passages?offset='+offset)));}
  const items=[...library.documents.map(x=>({...x,kind:'document'})),...library.lessons.map(x=>({...x,kind:'lesson'}))];
  const published=items.filter(x=>x.state==='published').length;
  if(!authenticated)return <main className="jcls-shell"><section className="jcls-login"><span className="jcls-icon"><Lock size={24}/></span><h1>{t("Learning Studio")}</h1><p className="jcls-muted">{t("A private workspace for teaching and reviewing JurisChron knowledge.")}</p><form onSubmit={login}>{cloud?<p>{t("Use your verified JurisChron owner account to open Learning Studio.")}</p>:<><label htmlFor="ls-token">{t("Owner access token")}</label><input id="ls-token" type="password" autoComplete="off" value={token} onChange={e=>setToken(e.target.value)} required/></>}<button disabled={busy||(!cloud&&!token)}>{cloud?t("Open Learning Studio"):t("Unlock Studio")}</button></form>{error&&<p role="alert" className="jcls-error">{uiMessage(error)}</p>}</section></main>;
  return <main className="jcls-shell">
    <header className="jcls-header"><div><div className="jcls-eyebrow"><Lock size={14}/>{" "+t("Owner workspace")}</div><h1>{t("Learning Studio")}</h1><p className="jcls-muted">{t("Teach, review and manage your assistant's knowledge.")}</p></div><button className="jcls-secondary" onClick={logout} disabled={busy}><LogOut size={16}/>{" "+t("Lock")}</button></header>
    <div className="jcls-stats"><div><FileText size={19}/><b>{library.documents.length}</b><span>{t("Documents")}</span></div><div><MessageSquare size={19}/><b>{library.lessons.length}</b><span>{t("Teaching entries")}</span></div><div><BookOpen size={19}/><b>{items.filter(x=>x.state==='draft').length}</b><span>{t("To review")}</span></div><div><ShieldCheck size={19}/><b>{cloud?items.length:published}</b><span>{cloud?t("Private chat knowledge"):t("Published to chat")}</span></div></div>
    <nav className="jcls-tabs" aria-label={t("Learning Studio sections")}>{[['teach','Teaching chat',MessageSquare],['upload','Upload documents',UploadCloud],['web','Learn from website',Search],['library','Knowledge library',Database]].map(([key,label,Icon])=><button key={key} className={tab===key?'jcls-active':''} onClick={()=>{setTab(key);setPreview(null);}} disabled={busy||(cloud&&key==='web')}><Icon size={16}/>{t(label)}</button>)}</nav>
    {error&&<p role="alert" className="jcls-error">{uiMessage(error)}</p>}{notice&&<p role="status" className="jcls-notice">{uiMessage(notice)}</p>}
    {tab==='teach'&&<div className="jcls-split"><section className="jcls-panel"><h2>{t("Ask your knowledge base")}</h2><p className="jcls-muted">{cloud?t("Saved documents and teaching entries are automatically searchable here and in your own general chat."):t("Search saved passages and teaching entries without AI generation. Drafts are visible here only.")}</p><div className="jcls-messages" aria-live="polite">{!chat.length&&<div className="jcls-empty"><Search size={28}/><p>{t("Ask about a document or a concept you have taught.")}</p></div>}{chat.map((turn,i)=><article key={i}><div className="jcls-question">{turn.question}</div><p>{turn.answer}</p>{turn.state&&<small>{t(labels[turn.state])}</small>}{turn.sources?.map((s,j)=><details key={j}><summary>{s.citation_id} · {s.filename||s.title} · {s.source_reference}</summary><p>{s.text}</p></details>)}<button className="jcls-secondary" onClick={()=>setLesson({question:turn.question,answer:'',source_note:''})}>{t("Teach a corrected answer")}</button></article>)}</div><form className="jcls-search" onSubmit={ask}><input aria-label={t("Ask learning workspace")} value={question} onChange={e=>setQuestion(e.target.value)} placeholder={t("Ask about your saved knowledge…")} required/><button disabled={busy||question.trim().length<2}>{t("Ask")}</button></form></section><section className="jcls-panel"><h2>{t("Teach a new answer")}</h2><p className="jcls-muted">{cloud?t("Save a corrected answer for automatic reuse in your private chat."):t("Save an answer as a draft. Publishing is a separate owner decision.")}</p><form onSubmit={saveLesson}><label>{t("Question")}<input required value={lesson.question} onChange={e=>setLesson({...lesson,question:e.target.value})} maxLength={1000}/></label><label>{t("Correct answer")}<textarea required rows={8} value={lesson.answer} onChange={e=>setLesson({...lesson,answer:e.target.value})} maxLength={15000}/></label><label>{t("Source or review note")}<textarea rows={3} value={lesson.source_note} onChange={e=>setLesson({...lesson,source_note:e.target.value})} placeholder={t("Book, page, or verified reference")} maxLength={2000}/></label><button disabled={busy}>{cloud?t("Save answer"):t("Save for review")}</button></form></section></div>}
    {tab==='upload'&&<section className="jcls-panel jcls-upload">
      <UploadCloud size={28}/><h2>{t("Add books or documents")}</h2>
      <p>{cloud?t("PDF, DOCX, TXT, Markdown and CSV. Up to 20 files per batch, 4 MiB each. Text extraction only."):t("PDF, DOCX, TXT, Markdown, CSV and images. Up to 20 files per batch, 32 MiB each.")}</p>
      <form onSubmit={ingest}>
        <label className="jcls-file"><span>{t("Choose one or more documents")}</span>
          <input ref={fileInput} type="file" multiple disabled={busy}
            accept={cloud?".pdf,.docx,.txt,.md,.csv":".pdf,.docx,.txt,.md,.csv,.png,.jpg,.jpeg,.webp"}
            onChange={selectFiles}/>
        </label>
        <button type="submit" disabled={busy||!files.length}>
          {busy?t("Processing..."):t("Extract and save")+" "+files.length+" "+t("draft(s)")}
        </button>
        {!!files.length&&<ul className="jcls-selected-files" aria-label={t("Selected files")}>
          {files.map((f,i)=><li key={i}>{f.name} ({(f.size/1024).toFixed(1)}{" "+t("KiB)")}</li>)}
        </ul>}
      </form>
      <p className="jcls-muted">{cloud?t("Readable text is indexed automatically for your private chat. Keep the original files separately."):t("Files are saved separately as drafts. Review and publish them in Knowledge library. Keep the original files separately.")}</p>
    </section>}
    {tab==='web'&&<section className="jcls-panel">
      <h2>{t("Learn from a website")}</h2>
      <p className="jcls-muted">{t("Import permitted public HTTPS pages and text PDFs. Related links on the same website can be explored automatically. Saved content remains private until you review and publish it.")}</p>
      <form onSubmit={importWebsite}>
        <label>{t("Website URL")}<input type="url" value={webUrl} onChange={e=>setWebUrl(e.target.value)} placeholder="https://www.indiacode.nic.in/…" required disabled={busy}/></label>
        <label>{t("Pages to explore")}<select value={webPages} onChange={e=>setWebPages(Number(e.target.value))} disabled={busy}>
          <option value={1}>{t("This page only")}</option><option value={4}>{t("This page and up to 3 linked pages")}</option><option value={6}>{t("This page and up to 5 linked pages")}</option>
        </select></label>
        <label style={{display:'flex',alignItems:'flex-start',gap:'10px'}}>
          <input type="checkbox" style={{width:'auto',marginTop:3}} checked={webPermission} onChange={e=>setWebPermission(e.target.checked)} disabled={busy}/>
          <span>{t("I have permission to store this content and make reviewed excerpts available to JurisChron users.")}</span>
        </label>
        <button disabled={busy||!webPermission||!webUrl.trim()}>{busy?t("Exploring website…"):t("Explore and save drafts")}</button>
      </form>
      {webResult&&<div className="jcls-web-results">
        <h3>{webResult.saved}{" "+t("saved ·")+" "}{webResult.duplicates}{" "+t("unchanged ·")+" "}{webResult.skipped.length}{" "+t("skipped")}</h3>
        {webResult.items.map((item,i)=><article key={i}><b>{item.title}</b><p className="jcls-muted" style={{overflowWrap:'anywhere'}}>{item.url}</p><small>{item.duplicate?t("Already saved"):item.passages+" "+t("passages awaiting review")}</small></article>)}
        {webResult.skipped.map((item,i)=><article key={'skip'+i}><b>{t("Skipped:")+" "}{item.reason}</b><p className="jcls-muted" style={{overflowWrap:'anywhere'}}>{item.url}</p></article>)}
        <button className="jcls-secondary" onClick={()=>{setTab('library');setPreview(null);}} disabled={busy}>{t("Review imported sources")}</button>
      </div>}
      <p className="jcls-muted">{t("No private or login-only pages, unrestricted crawling, or JavaScript execution. Updated sources are separate drafts; review the latest edition before publishing.")}</p>
    </section>}
    {tab==='library'&&<section className="jcls-panel"><div className="jcls-heading"><h2>{t("Knowledge library")}</h2><button className="jcls-secondary" onClick={()=>run(refresh)} disabled={busy}>{t("Refresh")}</button></div>{!items.length?<p className="jcls-muted">{t("Your library is empty.")}</p>:<div className="jcls-items">{items.map(item=><article key={item.id}><div className="jcls-heading"><h3>{item.filename||item.question}</h3><span className={'jcls-status '+item.state}>{t(labels[item.state])}</span></div>{cloud&&item.original_state&&<small className="jcls-muted">{t("Original desktop status:")+" "}{t(labels[item.original_state])}</small>}{item.answer&&<p className="jcls-lesson">{item.answer}</p>}{item.warnings&&<p className="jcls-warning">{item.warnings}</p>}{item.source_note&&<p className="jcls-muted">{item.source_note}</p>}<div className="jcls-actions">{item.kind==='document'&&<button className="jcls-secondary" onClick={()=>inspect(item)} disabled={busy}>{t("Inspect extracted text")}</button>}<button className="jcls-secondary" disabled={busy||item.state==='private'} onClick={()=>change(item.kind,item,'private')}><Check size={15}/>{" "+t("Keep private")}</button>{item.state!=='published'&&<button disabled={busy||cloud} onClick={()=>change(item.kind,item,'published')}>{t("Publish")}</button>}{item.kind==='lesson'&&item.state!=='published'&&<button className="jcls-secondary" disabled={busy||cloud} onClick={()=>change(item.kind,item,'published',true)}>{t("Replace approved answer")}</button>}{item.state!=='draft'&&<button className="jcls-secondary" disabled={busy} onClick={()=>change(item.kind,item,'draft')}>{t("Return to review")}</button>}<button className="jcls-danger" onClick={()=>remove(item.kind,item)} disabled={busy}><Trash2 size={15}/>{" "+t("Delete")}</button></div></article>)}</div>}{preview&&<div className="jcls-preview"><div className="jcls-heading"><h3>{preview.document.filename}</h3><button className="jcls-secondary" onClick={()=>setPreview(null)}>{t("Close")}</button></div>{preview.passages.map(p=><article key={p.rowid}><b>{p.location}</b><p>{p.text}</p></article>)}<div className="jcls-actions"><button className="jcls-secondary" disabled={busy||preview.offset===0} onClick={()=>inspect(preview.document,Math.max(0,preview.offset-25))}><ChevronLeft size={16}/>{" "+t("Previous")}</button><span>{preview.offset+1} – {Math.min(preview.offset+25,preview.total)}{" "+t("of")+" "}{preview.total}</span><button className="jcls-secondary" disabled={busy||preview.offset+25>=preview.total} onClick={()=>inspect(preview.document,preview.offset+25)}>{t("Next")+" "}<ChevronRight size={16}/></button></div></div>}</section>}
  </main>;
}

