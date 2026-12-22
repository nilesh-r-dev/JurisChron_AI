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
 await assert.rejects(api('/learning/admin'),/not connected/)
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
