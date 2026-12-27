'use strict';
// Offline contract controls, not actual cloud or RAG evidence.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {createHash} = require('node:crypto');
const h=require('./annual-acceptance.cjs');
const docs=require('./annual-reports.json').documents;
const rbc=docs.filter(x=>x.company==='RBC');
const id='057e6297-2e1b-4c96-8fa1-3cb2470a1fcb';
const ids=['5c377c39-060a-4eab-ab1d-0f794ffa6e9c','6dbca463-fff5-4ace-a52b-8d89604bcc43'];
const uploaded=rbc.map((d,i)=>({filename:d.filename,document_id:ids[i],collection_id:id,file_size_bytes:d.bytes}));
const record={id,name:'RBC test',vector_db_name:'vectors_rbc',is_private:true};
const indexed={...record,status:'completed',files:uploaded.map(f=>({...f,chunk_count:12}))};
const cite={document_id:ids[0],page_number:23,chunk_id:'chunk-1',excerpt:'Net income CAD 16,240 million'};
const answer={structured_answer:{answer:'FY2024 CAD 16,240 million.',citations:[cite]}};
test('four issuer originals and year-specific fact anchors are pinned',()=>{h.validateManifest(docs);assert.equal(docs.reduce((n,x)=>n+x.pages,0),748);});
for(const value of ['https://example.com:3000','http://127.0.0.1.example:3000','http://127.0.0.1:3000/a','http://127.0.0.1:3000/?x=1','http://name:pass@localhost:3000','http://localhost']){
  test(`refuse non-private target ${value}`,()=>assert.throws(()=>h.loopbackOrigin(value)));
}
test('literal private loopback endpoints',()=>{assert.equal(h.loopbackOrigin('http://127.0.0.1:3000'),'http://127.0.0.1:3000');assert.equal(h.loopbackOrigin('http://localhost:3000'),'http://localhost:3000');});
test('duplicate/missing company-year refused',()=>assert.throws(()=>h.validateManifest([docs[0],docs[0],...docs.slice(2)])));
test('untrusted source or missing SHA refused',()=>{assert.throws(()=>h.validateManifest(docs.map((d,i)=>i===0?{...d,url:'https://example.com/report.pdf'}:d)));assert.throws(()=>h.validateManifest(docs.map((d,i)=>i===0?{...d,sha256:null}:d)));});
test('exact bytes verifier fails on tampering and shorter excerpt',()=>{const b=Buffer.from('%PDF-test-only');const d={filename:'synthetic-unit.pdf',bytes:b.length,sha256:createHash('sha256').update(b).digest('hex')};h.verifyBytes(b,d);assert.throws(()=>h.verifyBytes(Buffer.from('%PDF-tamper!!!'),d));assert.throws(()=>h.verifyBytes(b.subarray(0,7),d));});
test('authentication controls must all explicitly deny',()=>{h.checkAuthDenials([401,403,401,401]);for(const x of [[401,403,200,401],[401,403,500,401],[401,403],[401,403,302,401]])assert.throws(()=>h.checkAuthDenials(x));});
test('app-only state and actual token required; no cached-user acceptance',()=>{const origin='http://localhost:3000';const state={origins:[{origin,localStorage:[{name:'access_token',value:'header.payload.signature'}]}]};assert.equal(h.verifyStorageState(state,origin),'header.payload.signature');assert.throws(()=>h.verifyStorageState({origins:[{origin,localStorage:[{name:'cached_user_info',value:'{}'}]}]},origin));assert.throws(()=>h.verifyStorageState({origins:[...state.origins,{origin:'https://other.example',localStorage:[]}]},origin));assert.throws(()=>h.verifyStorageState(state,'http://localhost:3001'));});
test('actual expired-session control contract',()=>{const jwt='header.'+Buffer.from(JSON.stringify({exp:123})).toString('base64url')+'.signature';const controls=[{kind:'known_test_credential',token:'test-marker'},{kind:'expired_session',token:jwt}];assert.deepEqual(h.verifyControlTokens(controls,'actual-token',124000),['test-marker',jwt]);assert.throws(()=>h.verifyControlTokens(controls,'actual-token',122000));assert.throws(()=>h.verifyControlTokens(controls.slice(0,1),'actual-token',124000));assert.throws(()=>h.verifyControlTokens(controls,'test-marker',124000));});
test('new collection must be private with real identity',()=>{h.checkCollection(record,'RBC test');assert.throws(()=>h.checkCollection({...record,is_private:false},'RBC test'));assert.throws(()=>h.checkCollection({...record,vector_db_name:''},'RBC test'));});
test('two exact source uploads only',()=>{h.checkUploaded(uploaded,rbc,id);assert.throws(()=>h.checkUploaded(uploaded.slice(0,1),rbc,id));assert.throws(()=>h.checkUploaded(uploaded.map((x,i)=>i?{...x,file_size_bytes:0}:x),rbc,id));assert.throws(()=>h.checkUploaded(uploaded.map(x=>({...x,document_id:ids[0]})),rbc,id));});
test('indexed file counts and identity are strict',()=>{h.checkIndexed(indexed,uploaded,rbc,record);assert.throws(()=>h.checkIndexed({...indexed,status:'processing'},uploaded,rbc,record));assert.throws(()=>h.checkIndexed({...indexed,files:indexed.files.map(f=>({...f,chunk_count:0}))},uploaded,rbc,record));assert.throws(()=>h.checkIndexed({...indexed,files:indexed.files.map(f=>({...f,chunk_count:1}))},uploaded,rbc,record));assert.throws(()=>h.checkIndexed({...indexed,files:indexed.files.map(f=>({...f,document_id:ids[0]}))},uploaded,rbc,record));});
test('exact year amount, currency and source metadata required',()=>{h.checkAnswer(answer,rbc[0],ids[0],ids);assert.throws(()=>h.checkAnswer(answer,rbc[1],ids[1],ids));assert.throws(()=>h.checkAnswer({structured_answer:{...answer.structured_answer,answer:'FY2024 USD 16,240 million'}},rbc[0],ids[0],ids));assert.throws(()=>h.checkAnswer({structured_answer:{...answer.structured_answer,answer:'FY2024 CAD 116,240 million'}},rbc[0],ids[0],ids));assert.throws(()=>h.checkAnswer({structured_answer:{...answer.structured_answer,answer:'FY2024 CAD 16,240.5 million'}},rbc[0],ids[0],ids));assert.throws(()=>h.checkAnswer({structured_answer:{...answer.structured_answer,answer:'FY2024 CAD 16,240'}},rbc[0],ids[0],ids));});
for(const update of [{page_number:0},{page_number:25},{chunk_id:null},{document_id:id},{document_id:ids[1]},{excerpt:'other text'}]){
  test('reject wrong or incomplete citation '+Object.keys(update).join(','),()=>assert.throws(()=>h.checkAnswer({structured_answer:{...answer.structured_answer,citations:[{...cite,...update}]}},rbc[0],ids[0],ids)));
}
test('abstention must not leak another collection amount or document',()=>{const d=docs.find(d=>d.company==='IBM'&&d.year===2025);h.checkAbstention({answer:'Cannot determine from these reports.',structured_answer:{citations:[]}},d,ids);assert.throws(()=>h.checkAbstention({answer:'Cannot determine, but 67,535 USD million.'},d,ids));assert.throws(()=>h.checkAbstention({answer:'Cannot determine from these reports.',structured_answer:{citations:[{document_id:id}]}},d,ids));});
