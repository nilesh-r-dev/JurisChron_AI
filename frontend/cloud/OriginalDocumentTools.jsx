import { t, uiMessage, useLanguage } from "../src/i18n/language.jsx";
import { useState,useEffect,useRef } from 'react'
import { Plus,Download,FileText,Pencil,Trash2 } from 'lucide-react'
import { useWorkspaceApi } from './OriginalContext'
export function MemberCaseActions({ui}){
  useLanguage();
 const api=useWorkspaceApi(),[busy,setBusy]=useState(false),[error,setError]=useState('')
 async function create(){const title=window.prompt(t("Name your new private case"));if(!title?.trim())return;setBusy(true);setError('');try{const d=await api('/cases','POST',{title:title.trim()});ui.newChat(d.case_id);await ui.refresh()}catch(e){setError(e.message)}finally{setBusy(false)}}
 return <div className="research-controls"><button className="outline" disabled={busy||ui.busy} onClick={create}><Plus size={16}/>{" "+t("Create empty case")}</button>{error&&<small role="alert">{uiMessage(error)}</small>}</div>
}
const isImage=d=>d.media_type?.startsWith('image/')
const documentStatus=d=>d.deletion_pending?'Deletion pending':!d.uploaded?'Upload incomplete':!isImage(d)?d.index_status:({ready:'OCR indexed',partial:'OCR indexed · review text',no_text:'No readable text',failed:'OCR needs retry',pending:'Awaiting OCR'}[d.index_status]||'Stored image')
export function MemberDocumentManager({ui,onChanged,caseLibrary=false}){
  useLanguage();
 const api=useWorkspaceApi(),[id,setId]=useState(ui.caseId||''),[docs,setDocs]=useState([]),[busy,setBusy]=useState(false),[error,setError]=useState(''),[note,setNote]=useState(''),[rev,setRev]=useState(0)
 const input=useRef(null),[reportMode,setReportMode]=useState('brief')
 const [editing,setEditing]=useState(null),[filename,setFilename]=useState(''),[loading,setLoading]=useState(false)
 useEffect(()=>{let live=true;setDocs([]);setLoading(!!id);if(id)api('/cloud-documents/'+id).then(d=>{if(live)setDocs(d.documents)}).catch(e=>{if(live)setError(e.message)}).finally(()=>{if(live)setLoading(false)});return()=>{live=false}},[id,rev,api])
 async function run(fn,refresh=true){setBusy(true);setError('');setNote('');try{await fn();if(refresh){await ui.refresh();onChanged?.()}}catch(e){setError(e.message)}finally{setBusy(false);setRev(n=>n+1)}}
 async function rename(d){
   const next=filename.trim()
   if(!next||next===d.filename){setEditing(null);return}
   await run(async()=>{await api('/cloud-document/'+d.id,'PATCH',{filename:next});setDocs(items=>items.map(item=>item.id===d.id?{...item,filename:next}:item));setEditing(null);setNote('Document name updated.')})
 }
 function remove(d){
   if(!window.confirm(t("Delete \"")+d.filename+t("\"? The file and its indexed text will be removed. Previous chat excerpts are retained. This cannot be undone.")))return
   run(async()=>{await api('/cloud-document/'+d.id,'DELETE');setDocs(items=>items.filter(item=>item.id!==d.id));setEditing(null);setNote('Document deleted.')})
 }
 return <section className={'dashboard-panel cloud-original-doc-manager'+(caseLibrary?' case-library-doc-manager':'')}><h2>{t("Manage private documents")}</h2><div className="research-controls"><select value={id} aria-label={t("Manage case")} disabled={busy} onChange={e=>{setDocs([]);setLoading(!!e.target.value);setId(e.target.value);setEditing(null);setError('');setNote('')}}><option value="">{t("Select a case")}</option>{ui.cases.map(c=><option key={c.case_id} value={c.case_id}>{c.case_number}</option>)}</select>{id&&<><input ref={input} hidden type="file" multiple accept=".pdf,.docx,.txt,.jpg,.jpeg,.png,.webp" onChange={e=>{const files=Array.from(e.target.files);e.target.value='';if(files.length)run(async()=>{const r=await api('/cloud-upload/'+id,'POST',files);setNote(`${r.uploaded_count} of ${files.length} files uploaded.`+(r.ocr_count?' '+r.ocr_count+' images indexed.':'')+(r.index_warnings.length?' '+r.index_warnings.join('; '):''));if(r.upload_warnings.length)setError(r.upload_warnings.join('; '))})}}/><button className="outline" disabled={busy} onClick={()=>input.current.click()}>{t("Add documents to this case")}</button><select aria-label={t("Report type")} value={reportMode} disabled={busy} onChange={e=>setReportMode(e.target.value)}><option value="brief">{t("Professional case brief")}</option><option value="evidence">{t("Case brief with evidence")}</option></select><button className="outline" disabled={busy} onClick={()=>run(()=>api('/cloud-report/'+id,'GET',{mode:reportMode}),false)}><Download size={15}/>{" "+t("Download case PDF")}</button></>}</div>
 {docs.map(d=><div className="service-row jc-document-row" key={d.id}>
   <div className="jc-document-name">
     {editing===d.id?<form className="jc-document-edit" onSubmit={e=>{e.preventDefault();rename(d)}}>
       <input aria-label={t("Document name")} maxLength={255} value={filename} onChange={e=>setFilename(e.target.value)} disabled={busy} autoFocus required/>
       <button className="outline" type="submit" disabled={busy||!filename.trim()}>{t("Save")}</button>
       <button className="outline" type="button" disabled={busy} onClick={()=>setEditing(null)}>{t("Cancel")}</button>
     </form>:<><span><FileText size={15}/> {d.filename}</span><small>{t(documentStatus(d))}</small></>}
   </div>
   {editing!==d.id&&<div className="jc-document-buttons">
     {d.uploaded&&!d.deletion_pending&&!['ready','partial'].includes(d.index_status)&&<button className="outline" disabled={busy} onClick={()=>run(async()=>{const r=await api('/cloud-index/'+d.id,'POST');setNote(documentStatus({...d,index_status:r.index_status}))})}>{isImage(d)?t("Run OCR"):t("Index")}</button>}
     <button className="outline" disabled={busy||!d.uploaded||d.deletion_pending} onClick={()=>run(()=>api('/cloud-download/'+d.id,'GET',{filename:d.filename}),false)}><Download size={15}/>{" "+t("Download")}</button>
     <button className="outline" disabled={busy||d.deletion_pending} onClick={()=>{setFilename(d.filename);setEditing(d.id);setError('')}}><Pencil size={15}/>{" "+t("Edit name")}</button>
     <button className="outline jc-document-delete" disabled={busy} onClick={()=>remove(d)}><Trash2 size={15}/> {d.deletion_pending?t("Retry delete"):t("Delete")}</button>
   </div>}
 </div>)}
 {loading&&!busy&&<p role="status">{t("Loading documents…")}</p>}
 {id&&!loading&&!docs.length&&!busy&&!error&&<p>{t("No documents in this case.")}</p>}
 {busy&&<p role="status">{t("Working…")}</p>}{error&&<p role="alert" className="error">{uiMessage(error)}</p>}{note&&<p role="status">{uiMessage(note)}</p>}<small>{t("PDF, DOCX, TXT and images (10 MB maximum). Image text is extracted automatically. Extracted-record numbers are not original page numbers.")}</small></section>
}
