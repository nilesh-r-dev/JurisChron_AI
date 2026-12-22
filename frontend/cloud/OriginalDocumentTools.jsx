import { useState,useEffect,useRef } from 'react'
import { Plus,Download,FileText } from 'lucide-react'
import { useWorkspaceApi } from './OriginalContext'
export function MemberCaseActions({ui}){
 const api=useWorkspaceApi(),[busy,setBusy]=useState(false),[error,setError]=useState('')
 async function create(){const title=window.prompt('Name your new private case');if(!title?.trim())return;setBusy(true);setError('');try{const d=await api('/cases','POST',{title:title.trim()});ui.newChat(d.case_id);await ui.refresh()}catch(e){setError(e.message)}finally{setBusy(false)}}
 return <div className="research-controls"><button className="outline" disabled={busy||ui.busy} onClick={create}><Plus size={16}/> Create empty case</button>{error&&<small role="alert">{error}</small>}</div>
}
export function MemberDocumentManager({ui,onChanged}){
 const api=useWorkspaceApi(),[id,setId]=useState(ui.caseId||''),[docs,setDocs]=useState([]),[busy,setBusy]=useState(false),[error,setError]=useState(''),[note,setNote]=useState(''),[rev,setRev]=useState(0)
 const input=useRef(null)
 useEffect(()=>{let live=true;setDocs([]);if(id)api('/cloud-documents/'+id).then(d=>{if(live)setDocs(d.documents)}).catch(e=>{if(live)setError(e.message)});return()=>{live=false}},[id,rev,api])
 async function run(fn,refresh=true){setBusy(true);setError('');setNote('');try{await fn();if(refresh){await ui.refresh();onChanged?.()}}catch(e){setError(e.message)}finally{setBusy(false);setRev(n=>n+1)}}
 return <section className="dashboard-panel cloud-original-doc-manager"><h2>Manage private documents</h2><div className="research-controls"><select value={id} aria-label="Manage case" disabled={busy} onChange={e=>setId(e.target.value)}><option value="">Select a case</option>{ui.cases.map(c=><option key={c.case_id} value={c.case_id}>{c.case_number}</option>)}</select>{id&&<><input ref={input} hidden type="file" multiple accept=".pdf,.docx,.txt" onChange={e=>{const files=Array.from(e.target.files);e.target.value='';if(files.length)run(async()=>{const r=await api('/cloud-upload/'+id,'POST',files);setNote(r.warnings.join('; ')||'Documents uploaded and indexed.')})}}/><button className="outline" disabled={busy} onClick={()=>input.current.click()}>Add documents to this case</button><button className="outline" disabled={busy} onClick={()=>run(()=>api('/cloud-report/'+id),false)}>Download case PDF</button></>}</div>
 {docs.map(d=><div className="service-row" key={d.id}><span><FileText size={15}/> {d.filename} · {d.index_status}</span><span>{d.uploaded&&!['ready','partial'].includes(d.index_status)&&<button className="outline" disabled={busy} onClick={()=>run(async()=>{const r=await api('/cloud-index/'+d.id,'POST');setNote(r.index_status)})}>Index</button>} <button className="outline" disabled={busy||!d.uploaded} onClick={()=>run(()=>api('/cloud-download/'+d.id,'GET',{filename:d.filename}),false)}><Download size={15}/> Download</button></span></div>)}
 {busy&&<p role="status">Working…</p>}{error&&<p role="alert" className="error">{error}</p>}{note&&<p role="status">{note}</p>}<small>PDF, DOCX and TXT (10 MB maximum). OCR and case/document deletion are not yet connected. Extracted-record numbers are not original page numbers.</small></section>
}
