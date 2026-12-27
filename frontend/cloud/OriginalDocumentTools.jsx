import { useState,useEffect,useRef } from 'react'
import { Plus,Download,FileText } from 'lucide-react'
import { useWorkspaceApi } from './OriginalContext'
export function MemberCaseActions({ui}){
 const api=useWorkspaceApi(),[busy,setBusy]=useState(false),[error,setError]=useState('')
 async function create(){const title=window.prompt('Name your new private case');if(!title?.trim())return;setBusy(true);setError('');try{const d=await api('/cases','POST',{title:title.trim()});ui.newChat(d.case_id);await ui.refresh()}catch(e){setError(e.message)}finally{setBusy(false)}}
 return <div className="research-controls"><button className="outline" disabled={busy||ui.busy} onClick={create}><Plus size={16}/> Create empty case</button>{error&&<small role="alert">{error}</small>}</div>
}
const isImage=d=>d.media_type?.startsWith('image/')
const documentStatus=d=>!d.uploaded?'Upload incomplete':!isImage(d)?d.index_status:({ready:'OCR indexed',partial:'OCR indexed · review text',no_text:'No readable text',failed:'OCR needs retry',pending:'Awaiting OCR'}[d.index_status]||'Stored image')
export function MemberDocumentManager({ui,onChanged}){
 const api=useWorkspaceApi(),[id,setId]=useState(ui.caseId||''),[docs,setDocs]=useState([]),[busy,setBusy]=useState(false),[error,setError]=useState(''),[note,setNote]=useState(''),[rev,setRev]=useState(0)
 const input=useRef(null)
 useEffect(()=>{let live=true;setDocs([]);if(id)api('/cloud-documents/'+id).then(d=>{if(live)setDocs(d.documents)}).catch(e=>{if(live)setError(e.message)});return()=>{live=false}},[id,rev,api])
 async function run(fn,refresh=true){setBusy(true);setError('');setNote('');try{await fn();if(refresh){await ui.refresh();onChanged?.()}}catch(e){setError(e.message)}finally{setBusy(false);setRev(n=>n+1)}}
 return <section className="dashboard-panel cloud-original-doc-manager"><h2>Manage private documents</h2><div className="research-controls"><select value={id} aria-label="Manage case" disabled={busy} onChange={e=>setId(e.target.value)}><option value="">Select a case</option>{ui.cases.map(c=><option key={c.case_id} value={c.case_id}>{c.case_number}</option>)}</select>{id&&<><input ref={input} hidden type="file" multiple accept=".pdf,.docx,.txt,.jpg,.jpeg,.png,.webp" onChange={e=>{const files=Array.from(e.target.files);e.target.value='';if(files.length)run(async()=>{const r=await api('/cloud-upload/'+id,'POST',files);setNote(`${r.uploaded_count} of ${files.length} files uploaded.`+(r.ocr_count?' '+r.ocr_count+' images indexed.':'')+(r.index_warnings.length?' '+r.index_warnings.join('; '):''));if(r.upload_warnings.length)setError(r.upload_warnings.join('; '))})}}/><button className="outline" disabled={busy} onClick={()=>input.current.click()}>Add documents to this case</button><button className="outline" disabled={busy} onClick={()=>run(()=>api('/cloud-report/'+id),false)}>Download case PDF</button></>}</div>
 {docs.map(d=><div className="service-row" key={d.id}><span><FileText size={15}/> {d.filename} · {documentStatus(d)}</span><span>{d.uploaded&&!['ready','partial'].includes(d.index_status)&&<button className="outline" disabled={busy} onClick={()=>run(async()=>{const r=await api('/cloud-index/'+d.id,'POST');setNote(documentStatus({...d,index_status:r.index_status}))})}>{isImage(d)?'Run OCR':'Index'}</button>} <button className="outline" disabled={busy||!d.uploaded} onClick={()=>run(()=>api('/cloud-download/'+d.id,'GET',{filename:d.filename}),false)}><Download size={15}/> Download</button></span></div>)}
 {busy&&<p role="status">Working…</p>}{error&&<p role="alert" className="error">{error}</p>}{note&&<p role="status">{note}</p>}<small>PDF, DOCX, TXT and images (10 MB maximum). Image text is extracted automatically. Extracted-record numbers are not original page numbers.</small></section>
}
