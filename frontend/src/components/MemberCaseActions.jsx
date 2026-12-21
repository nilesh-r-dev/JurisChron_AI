import { useState, useEffect, useRef } from "react";
import { Plus, Trash2, Download, ThumbsUp, ThumbsDown } from "lucide-react";
import { useWorkspaceApi, useMemberWorkspace } from "../hooks/useWorkspaceApi";

export function MemberCaseActions({ui}) {
  const api=useWorkspaceApi(),member=useMemberWorkspace();
  const [busy,setBusy]=useState(false),[error,setError]=useState("");
  if(!member)return null;
  async function create(){
    const title=window.prompt("Name your new private case");
    if(!title?.trim())return;
    setBusy(true);setError("");
    try{const d=await api("/cases","POST",{title:title.trim()});ui.newChat(d.case_id);await ui.refresh();}
    catch(e){setError(e.message);}finally{setBusy(false);}
  }
  return <div className="research-controls"><button className="outline" disabled={busy||ui.busy} onClick={create}><Plus size={16}/> Create empty case</button>{error&&<small role="alert">{error}</small>}</div>;
}

export function MemberDocumentActions({ui,id,documentId,onChanged}) {
  const member=useMemberWorkspace(),api=useWorkspaceApi();
  const [busy,setBusy]=useState(false),[error,setError]=useState("");
  if(!member||!id)return null;
  async function remove(){
    if(!window.confirm(documentId?"Delete this document? Existing chat excerpts are retained.":"Delete this case, its documents and linked chats?"))return;
    setBusy(true);setError("");
    try{
      await api(documentId?"/documents/"+encodeURIComponent(documentId):"/cases/"+encodeURIComponent(id),"DELETE");
      if(!documentId&&ui.active?.case_id===id)ui.newChat();
      await ui.refresh();onChanged?.();
    }catch(e){setError(e.message);}finally{setBusy(false);}
  }
  return <span style={{display:"inline-flex",alignItems:"center",gap:8,flexWrap:"wrap"}}>
    {documentId&&<a className="outline" href={"/api/member/documents/"+encodeURIComponent(documentId)+"/download"} title="Download original"><Download size={15}/> Download</a>}
    <button type="button" className="outline" onClick={remove} disabled={busy||ui.busy}><Trash2 size={15}/> {documentId?"Delete document":"Delete case"}</button>
    {error&&<small role="alert">{error}</small>}
  </span>;
}

export function MemberFeedback({data}) {
  const member=useMemberWorkspace(),api=useWorkspaceApi();
  const [rating,setRating]=useState(data.rating),[busy,setBusy]=useState(false),[error,setError]=useState("");
  if(!member||!data.member_turn_id)return null;
  async function rate(value){
    setBusy(true);setError("");
    try{await api("/turns/"+encodeURIComponent(data.member_turn_id)+"/feedback","POST",{rating:value,comment:""});setRating(value);}
    catch(e){setError(e.message);}finally{setBusy(false);}
  }
  return <div style={{display:"flex",gap:8,alignItems:"center",marginTop:10}}><button className="icon" type="button" aria-label="Helpful answer" aria-pressed={rating==="up"} disabled={busy} onClick={()=>rate("up")}><ThumbsUp size={17}/></button><button className="icon" type="button" aria-label="Unhelpful answer" aria-pressed={rating==="down"} disabled={busy} onClick={()=>rate("down")}><ThumbsDown size={17}/></button>{error&&<small role="alert">{error}</small>}</div>;
}

export function MemberDocumentManager({ui,onChanged,legacyRecords}) {
  const api=useWorkspaceApi();
  const [caseId,setCaseId]=useState(ui?.caseId||"");
  const [docs,setDocs]=useState([]),[error,setError]=useState(""),[busy,setBusy]=useState(false),[revision,setRevision]=useState(0);
  const fileInput=useRef(null);
  useEffect(()=>{
    let live=true;setDocs([]);setError("");
    if(caseId)api("/document-pages/"+encodeURIComponent(caseId)).then(r=>{
      if(live){const seen=new Map();for(const p of r.pages||[])if(!seen.has(p.document_id))seen.set(p.document_id,p);setDocs([...seen.values()]);}
    }).catch(e=>{if(live)setError(e.message);});
    return ()=>{live=false;};
  },[caseId,revision,api]);
  function changed(){setRevision(v=>v+1);onChanged?.();}
  async function upload(files){
    if(!files.length||!caseId)return;setBusy(true);setError("");
    try{
      for(const file of files){
        const response=await fetch("/api/member/cases/"+encodeURIComponent(caseId)+"/documents?filename="+encodeURIComponent(file.name),{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/octet-stream"},body:file});
        const data=await response.json();
        if(!response.ok)throw Error(typeof data.detail==="string"?data.detail:"Upload failed");
      }
      await ui.refresh();
    }catch(e){setError(e.message);}finally{setBusy(false);changed();}
  }
  return <div className="dashboard-panel" style={{margin:"12px 30px 0",maxHeight:"35vh",overflow:"auto",flexShrink:0}}>
    <details><summary style={{cursor:"pointer"}}>Manage private documents</summary>
      <div className="research-controls">
        <select aria-label="Manage case" value={caseId} onChange={e=>setCaseId(e.target.value)}><option value="">Select a case</option>{(ui?.cases||[]).map(c=><option key={c.case_id} value={c.case_id}>{c.case_number||c.case_id}</option>)}</select>
        {caseId&&<><input type="file" hidden multiple accept=".pdf,.docx,.txt,.md,.csv" ref={fileInput} onChange={e=>{const f=Array.from(e.target.files);e.target.value="";upload(f);}}/><button type="button" className="outline" disabled={busy} onClick={()=>fileInput.current?.click()}>Add documents to this case</button>
        <MemberDocumentActions ui={ui} id={caseId} onChanged={()=>{setCaseId("");changed();}}/></>}
      </div>
      {docs.map(d=><div className="service-row" key={d.document_id}><span>{d.filename}</span><MemberDocumentActions ui={ui} id={caseId} documentId={d.document_id} onChanged={changed}/></div>)}
      {error&&<p role="alert" className="error">{error}</p>}
    </details>
    <small>{legacyRecords?"Numbers in the page/paragraph column are extracted-record indexes, not original PDF page numbers. The actual PDF page is shown next to the filename. ":""}Member uploads support selectable text, not scanned-image OCR.</small>
  </div>;
}
