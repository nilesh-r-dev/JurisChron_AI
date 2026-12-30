import { idPath, validateFile } from './client.js'
import {cleanPublicAnswer} from '../src/services/sourcePresentation.js'
const root='/api/member'
const pendingStates=['queued','running']
const imageName=name=>/\.(jpg|jpeg|png|webp)$/i.test(name||'')
const retryText='Could not generate a response. Please try again.'
const fallbackPrefixes=[
  'Ollama is offline. These passages are directly retrieved from your selected case.',
  'Ollama could not produce a source-linked answer. These passages are directly retrieved from your selected case.',
  'AI service is temporarily unavailable. These passages are directly retrieved from your selected case.',
  'JurisChron AI could not generate a source-linked answer. These passages are directly retrieved from your selected case.'
]
const knownUnavailable=new Set([
  'Ollama worker offline or not configured.',
  'Ollama is not running.',
  'Ollama is offline.',
  'AI generation is temporarily unavailable. Please try again shortly.',
  'AI generation is temporarily unavailable. Please try again or search your case documents.',
  'Enable AI answers to generate a response. Open Legal Research for public sources or select a case for private document retrieval.'
])
export function displayTurnAnswer(t){
  if(pendingStates.includes(t.status))return 'Generating response…'
  const answer=cleanPublicAnswer(t.answer,t.sources||[])
  if(typeof answer!=='string')return answer
  if(['retrieved','unavailable'].includes(t.status)){
    if(knownUnavailable.has(answer.trim()))return retryText
    for(const prefix of fallbackPrefixes){
      if(answer===prefix||answer.startsWith(prefix+'\n\n'))
        return 'Retrieved case passages (no generated answer).'+answer.slice(prefix.length)
    }
  }
  return answer
}
export const shapeSession=s=>({...s,session_id:s.id})
export const shapeCase=c=>({...c,case_id:c.id,case_number:c.title,page_count:null})
export const shapeSource=(s,i)=>({...s,citation_id:s.citation_id||'S'+(i+1),text:s.content??s.text??'',source_reference:s.source_reference||(imageName(s.filename)?'OCR passage '+(s.chunk_no+1):(s.page_no?'PDF page '+s.page_no+' · ':'')+'Passage '+(s.chunk_no+1))})
export const shapeTurn=t=>({...t,cloud:true,member_turn_id:['queued','running'].includes(t.status)?null:t.id,answer:displayTurnAnswer(t),sources:(t.sources||[]).map(shapeSource)})
export const shapeMessage=t=>({question:t.question,answer:shapeTurn(t).answer,response:shapeTurn(t)})
export async function downloadBlob(api,path,filename){
  const blob=await api(path,{download:true})
  const href=URL.createObjectURL(blob)
  const a=document.createElement('a');a.href=href;a.download=filename;a.click()
  setTimeout(()=>URL.revokeObjectURL(href),15000)
}
export function originalAdapter(api){
  const req=(path,method='GET',json)=>api(root+path,{method,...(json===undefined?{}:{json})})
  async function upload(id,files){
    const index_warnings=[],upload_warnings=[]
    let uploaded_count=0,ocr_count=0,ocr_partial_count=0
    for(const f of files){
      let doc
      try{
        validateFile(f)
        doc=await api(root+'/cases/'+idPath(id)+'/documents?filename='+encodeURIComponent(f.name),{method:'POST',file:f})
        uploaded_count++
      }catch(e){upload_warnings.push(f.name+': '+e.message);continue}
      try{const indexed=await req('/documents/'+idPath(doc.id)+'/index','POST')
        if(imageName(f.name)){
          if(indexed.index_status==='ready')ocr_count++
          else if(indexed.index_status==='partial'){ocr_count++;ocr_partial_count++;index_warnings.push(f.name+': OCR text may be incomplete')}
          else index_warnings.push(f.name+(indexed.index_status==='no_text'?': no readable text found':': OCR could not finish; retry from Documents'))
        }else if(!['ready','partial'].includes(indexed.index_status))index_warnings.push(f.name+': '+indexed.index_status)
      }catch{index_warnings.push(f.name+': indexing unavailable; retry from Documents')}
    }
    return {uploaded_count,ocr_count,ocr_partial_count,index_warnings,upload_warnings,warnings:[...upload_warnings,...index_warnings]}
  }
  const adapter=async(path,method='GET',data)=>{
    const clean=path.split('?')[0]
    let m
    // Explicit owner-only API paths. All authorization remains server-side.
    if(clean==='/learning/documents'&&method==='POST'){
      const f=data?.get?.('file')
      if(!f||!f.size||f.size>4*1024*1024||!/\.(pdf|docx|txt|md|csv)$/i.test(f.name))throw Error('Choose a supported non-empty file of up to 4 MiB.')
      return api('/api/learning/documents?filename='+encodeURIComponent(f.name),{method:'POST',file:f})
    }
    if((['/learning/library','/learning/health'].includes(clean)&&method==='GET')||
       (['/learning/lessons','/learning/chat'].includes(clean)&&method==='POST')){
      return api('/api'+clean,{method,...(data===undefined?{}:{json:data})})
    }
    if((m=clean.match(/^\/learning\/documents\/([a-f0-9-]+)\/passages$/i))&&method==='GET'){
      const offset=Number(new URLSearchParams(path.split('?')[1]||'').get('offset')||0)
      if(!Number.isInteger(offset)||offset<0||offset>20000)throw Error('Invalid passage offset.')
      return api('/api/learning/documents/'+idPath(m[1])+'/passages?offset='+offset,{method})
    }
    if((m=clean.match(/^\/learning\/library\/(document|lesson)\/([a-f0-9-]+)$/i))&&['PATCH','DELETE'].includes(method)){
      return api('/api/learning/library/'+m[1]+'/'+idPath(m[2]),{method,...(data===undefined?{}:{json:data})})
    }
    if(clean==='/chat/health'&&method==='GET')return {...await req('/chat/status'),status:'ok'}
    if(clean==='/cases'&&method==='GET'){
      const v=await req('/workspace/overview');return {cases:v.cases.map(shapeCase)}
    }
    if(clean==='/cases'&&method==='POST')return shapeCase(await req('/cases',method,{title:data.title}))
    if(clean==='/chat/sessions'){
      if(method==='GET'){const d=await req(clean);return {sessions:d.sessions.map(shapeSession),total:d.sessions.length}}
      if(method==='POST')return shapeSession(await req(clean,method,{case_id:data?.case_id||null}))
    }
    if((m=clean.match(/^\/chat\/sessions\/([a-f0-9-]+)$/i))){
      const route='/chat/sessions/'+idPath(m[1])
      if(method==='GET'){const d=await req(route);return {...shapeSession(d.session),messages:d.turns.map(shapeMessage)}}
      if(method==='PATCH')return shapeSession(await req(route,method,{title:data.title}))
      if(method==='DELETE')return req(route,method)
    }
    if(clean==='/chat/memory'&&method==='POST'){
      const route='/chat/sessions/'+idPath(data.session_id)+'/turns'
      const body={question:data.question,use_ollama:data.use_ollama===true,...(data.use_ollama===true&&data.allow_private_ai===true?{allow_private_ai:true}:{})}
      if(data.request_id)body.request_id=idPath(data.request_id)
      try{return shapeTurn(await req(route,'POST',body))}
      catch(error){
        // Safe only with the same server-enforced request identifier. Never
        // repeat an ordinary mutation or a quota/authentication failure.
        if(!body.request_id||!error.retryable||error.notSent)throw error
        return shapeTurn(await req(route,'POST',body))
      }
    }
    if((m=clean.match(/^\/turns\/([a-f0-9-]+)\/feedback$/i))&&method==='POST')return req('/chat/turns/'+idPath(m[1])+'/feedback','POST',{rating:data.rating,comment:data.comment||''})
    if(clean==='/upload-multiple'&&method==='POST'){
      const files=data.getAll('files')
      if(!files.length)throw Error('Choose a document')
      for(const f of files)validateFile(f)
      const c=await req('/cases','POST',{title:files[0].name.slice(0,200)})
      const result=await upload(c.id,files)
      return {case_id:c.id,...result}
    }
    if((m=clean.match(/^\/document-pages\/([a-f0-9-]+)(?:\/(\d+))?$/i))&&method==='GET'){
      const base='/workspace/cases/'+idPath(m[1])+'/records'
      const page=(r,i)=>({...r,page_number:i,source_page:r.page_no,filename:r.filename+(imageName(r.filename)?' · OCR passage '+(r.chunk_no+1):r.page_no?' · PDF page '+r.page_no:' · Passage '+(r.chunk_no+1)),total_lines:r.total_lines})
      if(m[2]){const r=await req(base+'/'+Number(m[2]));return {results:[{...page(r,Number(m[2])),text:r.content}]}}
      const d=await req(base);return {pages:d.records.map(r=>page(r,r.record_index))}
    }
    if((m=clean.match(/^\/timeline\/([a-f0-9-]+)$/i))&&method==='GET')return req('/workspace/cases/'+idPath(m[1])+'/timeline')
    if((m=clean.match(/^\/cloud-documents\/([a-f0-9-]+)$/i))&&method==='GET')return req('/cases/'+idPath(m[1])+'/documents')
    if((m=clean.match(/^\/cloud-upload\/([a-f0-9-]+)$/i))&&method==='POST')return upload(m[1],data)
    if((m=clean.match(/^\/cloud-document\/([a-f0-9-]+)$/i))&&['PATCH','DELETE'].includes(method))
      return req('/documents/'+idPath(m[1]),method,method==='PATCH'?{filename:data.filename}:undefined)
    if((m=clean.match(/^\/cloud-index\/([a-f0-9-]+)$/i))&&method==='POST')return req('/documents/'+idPath(m[1])+'/index','POST')
    if((m=clean.match(/^\/cloud-download\/([a-f0-9-]+)$/i))&&method==='GET')return downloadBlob(api,root+'/documents/'+idPath(m[1])+'/download',data?.filename||'document')
    if((m=clean.match(/^\/cloud-report\/([a-f0-9-]+)$/i))&&method==='GET'){
      const mode=data?.mode==='evidence'?'evidence':'brief'
      return downloadBlob(api,root+'/workspace/cases/'+idPath(m[1])+'/report?mode='+mode,'jurischron-case-'+mode+'.pdf')
    }
    if(clean==='/shared-search'&&method==='POST'){
      const v=await req('/shared/search','POST',{question:data.question,mode:data.mode||'all'})
      return {...v,answer:cleanPublicAnswer(v.answer,v.sources||[]),sources:(v.sources||[]).map(shapeSource)}
    }
    if((m=clean.match(/^\/cloud-search\/([a-f0-9-]+)$/i))&&method==='POST'){
      const v=await req('/cases/'+idPath(m[1])+'/search','POST',{question:data.question,overview:false})
      return {status:'retrieved',sources:v.sources.map(shapeSource),answer:v.sources.length?'Matching extracts from the selected case. Review the original records.':'No matching indexed passage found.'}
    }
    if(['/law-library/health','/judgments/health','/advanced/health'].includes(clean)&&method==='GET'){
      const d=await req('/workspace/overview')
      return {status:'ok',private_documents:d.document_count,private_cases:d.cases.length}
    }
    if(clean==='/advanced/evaluation/metrics'&&method==='GET')return req('/workspace/analytics')
    if(clean==='/duration/health'&&method==='GET')return {status:'unavailable',limitation:'Duration prediction is not available.'}
    throw Error('This feature is not available.')
  }
  return adapter
}
