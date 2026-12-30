import test from 'node:test'
import assert from 'node:assert/strict'
import {originalAdapter,shapeTurn} from './originalAdapter.js'
const id='00000000-0000-4000-8000-000000000001'
test('private cloud routes and default no worker consent',async()=>{
 const calls=[];const api=originalAdapter(async(path,opts)=>{calls.push([path,opts]);return {id,question:'hello',answer:'hi',sources:[],status:'ok'}})
 const ans=await api('/chat/memory','POST',{session_id:id,question:'hello'})
 assert.equal(ans.member_turn_id,id)
 assert.deepEqual(calls[0],[ '/api/member/chat/sessions/'+id+'/turns',{method:'POST',json:{question:'hello',use_ollama:false}}])
 await api('/chat/memory','POST',{session_id:id,question:'hello',use_ollama:true})
 assert.equal(calls[1][1].json.use_ollama,true)
 await assert.rejects(api('/learning/admin'),/not available/)
 await assert.rejects(api('/chat/memory','POST',{session_id:'../other',question:'hi'}),/Invalid/)
 assert.equal(calls.length,2)
})
test('queued jobs cannot be rated; original citations retain actual document and page',()=>{
 assert.equal(shapeTurn({id,status:'queued'}).member_turn_id,null)
 const ready=shapeTurn({id,status:'draft',answer:'Test [S1]',sources:[{document_id:id,filename:'x.pdf',content:'Test',page_no:4,chunk_no:1}]})
 assert.equal(ready.sources[0].source_reference,'PDF page 4 · Passage 2')
 assert.equal(ready.sources[0].text,'Test')
 assert.equal(ready.sources[0].document_id,id)
})
test('case and conversation aliases preserve IDs and titles',async()=>{
 const api=originalAdapter(async path=>path.endsWith('overview')?{cases:[{id,title:'Test',document_count:2}]}:{sessions:[{id,title:'Conversation'}]})
 assert.equal((await api('/cases')).cases[0].case_id,id)
 assert.equal((await api('/cases')).cases[0].case_number,'Test')
 assert.equal((await api('/chat/sessions?limit=200')).sessions[0].session_id,id)
})

// Imported answers retain their original citation label and locator.
test('historical source labels and references survive',()=>{const t=shapeTurn({id,status:'retrieved',answer:'See [S10]',sources:[{citation_id:'S10',source_reference:'Paragraph 16',content:'Fixture passage',chunk_no:0}]});assert.equal(t.sources[0].citation_id,'S10');assert.equal(t.sources[0].source_reference,'Paragraph 16');assert.equal(t.sources[0].text,'Fixture passage')})

test('Learning Studio adapter uses explicit authenticated routes', async()=>{
 const calls=[]
 const api=originalAdapter(async(path,opts)=>{calls.push([path,opts]);return {}})
 await api('/learning/library')
 await api('/learning/lessons','POST',{question:'Test?',answer:'Fixture'})
 await api('/learning/documents/'+id+'/passages?offset=25')
 await api('/learning/library/document/'+id,'PATCH',{state:'private'})
 const f=new File(['test'],'fixture.txt')
 const data=new FormData();data.append('file',f)
 await api('/learning/documents','POST',data)
 assert.deepEqual(calls.map(x=>x[0]),['/api/learning/library','/api/learning/lessons','/api/learning/documents/'+id+'/passages?offset=25','/api/learning/library/document/'+id,'/api/learning/documents?filename=fixture.txt'])
 assert.equal(calls[4][1].file.name,'fixture.txt')
 await assert.rejects(api('/learning/documents/'+id+'/passages?offset=-1'),/Invalid/)
 await assert.rejects(api('/learning/website-import','POST',{url:'https://example.test'}),/not available/)
})

test('public library search uses the authenticated shared route and keeps source links',async()=>{
 const calls=[];const api=originalAdapter(async(path,opts)=>{calls.push([path,opts]);return {status:'retrieved',sources:[{source_id:id,source_kind:'public_law',chunk_no:0,content:'Fixture',source_reference:'Article 191 · PDF page 3',source_url:'https://legislative.gov.in/fixture.pdf'}]}})
 const result=await api('/shared-search','POST',{question:'Article 191',mode:'law'})
 assert.equal(calls[0][0],'/api/member/shared/search')
 assert.equal(calls[0][1].json.mode,'law')
 assert.equal(result.sources[0].source_kind,'public_law')
 assert.equal(result.sources[0].source_url,'https://legislative.gov.in/fixture.pdf')
 assert.equal(result.sources[0].text,'Fixture')
 assert.equal(result.sources[0].source_reference,'Article 191 · PDF page 3')
 assert.equal(result.sources[0].document_id,undefined)
})

test('only deployment-status messages are simplified, not evidence or authored answers',()=>{
 const prefix='Ollama is offline. These passages are directly retrieved from your selected case.'
 const body='\n\n[S1] Original passage mentions Ollama.\n\nReview original records.'
 const t=shapeTurn({id,status:'retrieved',answer:prefix+body,sources:[]})
 assert.equal(t.answer,'Retrieved case passages (no generated answer).'+body)
 assert.equal(shapeTurn({id,status:'unavailable',answer:'Ollama worker offline or not configured.'}).answer,'Could not generate a response. Please try again.')
 assert.equal(shapeTurn({id,status:'draft',answer:'Ollama is not running.'}).answer,'Ollama is not running.')
 assert.equal(shapeTurn({id,status:'running',answer:'Waiting for your Ollama worker…'}).answer,'Generating response…')
})

test('private case processing only requested when explicitly enabled',async()=>{
 const calls=[];const api=originalAdapter(async(path,opts)=>{calls.push(opts.json);return {id,status:'draft',answer:'Fixture',sources:[]}})
 await api('/chat/memory','POST',{session_id:id,question:'Explain',use_ollama:true})
 await api('/chat/memory','POST',{session_id:id,question:'Explain',use_ollama:true,allow_private_ai:true})
 await api('/chat/memory','POST',{session_id:id,question:'Explain',use_ollama:false,allow_private_ai:true})
 assert.equal(calls[0].allow_private_ai,undefined)
 assert.equal(calls[1].allow_private_ai,true)
 assert.equal(calls[2].allow_private_ai,undefined)
})


test('multiple images upload to the same case and a failed file does not stop the batch',async()=>{
 const calls=[];const api=originalAdapter(async(path,opts)=>{calls.push([path,opts]);if(path.includes('filename=bad.png'))throw Error('Invalid file');return path.endsWith('/index')?{index_status:'no_text'}:{id}})
 const files=['first.png','bad.png','last.jpg'].map(name=>new File(['fixture'],name))
 const result=await api('/cloud-upload/'+id,'POST',files)
 assert.equal(result.uploaded_count,2)
 assert.equal(result.upload_warnings.length,1)
 assert.equal(result.index_warnings.length,2)
 assert.deepEqual(calls.filter(([p])=>p.includes('filename=')).map(([p,o])=>o.file.name),files.map(f=>f.name))
 const form=new FormData();for(const file of [files[0],files[2]])form.append('files',file)
 const created=await api('/upload-multiple','POST',form)
 assert.equal(created.case_id,id);assert.equal(created.uploaded_count,2)
 assert.equal(calls.filter(([p])=>p==='/api/member/cases').length,1)
})


test('indexed images show citations and OCR totals',async()=>{
 const api=originalAdapter(async path=>path.endsWith('/index')?{index_status:'ready'}:{id})
 const result=await api('/cloud-upload/'+id,'POST',['scan.jpg','scan.png'].map(name=>new File(['fixture'],name)))
 assert.equal(result.uploaded_count,2);assert.equal(result.ocr_count,2);assert.deepEqual(result.index_warnings,[])
 assert.equal(shapeTurn({id,status:'retrieved',answer:'Fixture [S1]',sources:[{filename:'scan.png',document_id:id,chunk_no:0,content:'Fixture'}]}).sources[0].source_reference,'OCR passage 1')
})

test('public citations are concise without changing quoted text or stored locators',async()=>{
 const {visibleSourceReference,cleanPublicAnswer}=await import('../src/services/sourcePresentation.js')
 const source={source_kind:'public_law',filename:'Bharatiya Nyaya Sanhita',source_reference:'Section 358 · PDF page 110',source_url:'https://legislative.gov.in/fixture.pdf',content:'A quotation about PDF page 110.',chunk_no:0}
 const privateSource={...source,source_kind:'private_case'}
 const answer='- **Bharatiya Nyaya Sanhita — Section 358 · PDF page 110:** A quotation about PDF page 110. [S1]'
 const expected='- **Bharatiya Nyaya Sanhita — Section 358:** A quotation about PDF page 110. [S1]'
 assert.equal(visibleSourceReference(source),'Section 358')
 assert.equal(visibleSourceReference(privateSource),source.source_reference)
 assert.equal(visibleSourceReference({...source,source_kind:'public_judgment',source_reference:'PDF page 110'}),'')
 assert.equal(cleanPublicAnswer(answer,[source]),expected)
 assert.equal(cleanPublicAnswer(answer,[privateSource]),answer)
 const result=shapeTurn({id,status:'retrieved',answer,sources:[source]})
 assert.equal(result.answer,expected)
 assert.equal(result.sources[0].source_reference,source.source_reference)
 assert.equal(result.sources[0].source_url,source.source_url)
 const api=originalAdapter(async()=>({status:'retrieved',answer,sources:[source]}))
 const research=await api('/shared-search','POST',{question:'Section 358'})
 assert.equal(research.answer,expected)
 assert.equal(research.sources[0].source_reference,source.source_reference)
 assert.equal(cleanPublicAnswer('### General information (not verified against the library)\n\nText'), '### General information (not source-verified)\n\nText')
})

test('document rename and deletion use explicit authenticated owner endpoints',async()=>{
 const calls=[];const api=originalAdapter(async(path,opts)=>{calls.push([path,opts]);return {id,deleted:true}})
 await api('/cloud-document/'+id,'PATCH',{filename:'Updated.pdf',owner_id:'ignored'})
 await api('/cloud-document/'+id,'DELETE',{case_id:'ignored'})
 assert.deepEqual(calls[0],['/api/member/documents/'+id,{method:'PATCH',json:{filename:'Updated.pdf'}}])
 assert.deepEqual(calls[1],['/api/member/documents/'+id,{method:'DELETE'}])
 await assert.rejects(()=>api('/cloud-document/not-a-uuid','DELETE'))
 assert.equal(calls.length,2)
})

test('case report modes use same authenticated endpoint and brief is default',async()=>{
 const calls=[],downloaded=[]
 const previous=globalThis.document,prevTimer=globalThis.setTimeout
 try {
   globalThis.document={createElement:()=>({click(){downloaded.push(this.download)}})}
   globalThis.setTimeout=(fn)=>{fn();return 0}
   const api=originalAdapter(async(path,opts)=>{calls.push([path,opts]);return new Blob(['fixture'],{type:'application/pdf'})})
   await api('/cloud-report/'+id)
   await api('/cloud-report/'+id,'GET',{mode:'evidence'})
   await api('/cloud-report/'+id,'GET',{mode:'invalid'})
   assert.deepEqual(calls.map(x=>x[0]),['/api/member/workspace/cases/'+id+'/report?mode=brief','/api/member/workspace/cases/'+id+'/report?mode=evidence','/api/member/workspace/cases/'+id+'/report?mode=brief'])
   assert.deepEqual(downloaded,['jurischron-case-brief.pdf','jurischron-case-evidence.pdf','jurischron-case-brief.pdf'])
   assert.ok(calls.every(x=>x[1].download===true))
 }finally{globalThis.document=previous;globalThis.setTimeout=prevTimer}
})

test('an interrupted chat submission reuses the exact same request identifier once',async()=>{
 const {ApiRequestError}=await import('./client.js')
 const id='00000000-0000-4000-8000-000000000a01'
 const requestId='00000000-0000-4000-8000-000000000a02'
 const calls=[]
 const api=originalAdapter(async(path,opts)=>{
   calls.push([path,opts]);if(calls.length===1)throw new ApiRequestError('gateway',504,true)
   return {id:requestId,question:'hello',answer:'',status:'running',sources:[]}
 })
 const t=await api('/chat/memory','POST',{session_id:id,question:'hello',use_ollama:true,request_id:requestId})
 assert.equal(t.id,requestId);assert.equal(t.status,'running');assert.equal(calls.length,2)
 assert.deepEqual(calls[0],calls[1]);assert.equal(calls[0][1].json.request_id,requestId)
})
test('chat adapter does not replay a quota or unauthenticated mutation',async()=>{
 const {ApiRequestError}=await import('./client.js')
 const id='00000000-0000-4000-8000-000000000a01'
 let calls=0
 const api=originalAdapter(async()=>{calls++;throw new ApiRequestError('limit',429,false)})
 await assert.rejects(api('/chat/memory','POST',{session_id:id,question:'hello',request_id:id}),/limit/)
 assert.equal(calls,1)
})

test('chat does not restart an exhausted readiness wait when the request was never sent',async()=>{
 const {ApiRequestError}=await import('./client.js')
 const id='00000000-0000-4000-8000-000000000a01'
 let calls=0
 const api=originalAdapter(async()=>{calls++;throw new ApiRequestError('not ready',503,true,true)})
 await assert.rejects(api('/chat/memory','POST',{session_id:id,question:'hello',request_id:id}),/not ready/)
 assert.equal(calls,1)
})
