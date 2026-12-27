'use strict';
// Operator-run proof against an already deployed, authenticated private staging
// instance. Never provisions cloud resources, generates credentials, or mocks IO.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { createHash, randomUUID } = require('node:crypto');
const { execFileSync } = require('node:child_process');
const manifest = require('./annual-reports.json');
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const sha = x => createHash('sha256').update(x).digest('hex');
const sorted = values => [...values].sort();
const normalizeAmount = (s, amount) => {
  // Exact amount, optionally with comma thousands separator. Don't match a
  // number embedded in a larger one (e.g. 1203690).
  const unformatted = amount.replaceAll(',', '');
  const pattern = `${amount}|${unformatted}`;
  return new RegExp(`(?<!\\d)(?<!\\d[.,])(?:${pattern})(?!\\d|[.,]\\d)`).test(String(s));
};

function loopbackOrigin(value) {
  const u = new URL(value);
  assert(u.protocol === 'http:' && ['127.0.0.1', 'localhost'].includes(u.hostname));
  assert(u.port && u.pathname === '/' && !u.username && !u.password && !u.search && !u.hash);
  return u.origin;
}
function validateManifest(docs) {
  assert.deepEqual(sorted(docs.map(x => `${x.company}:${x.year}`)), ['IBM:2024','IBM:2025','RBC:2024','RBC:2025']);
  for (const d of docs) {
    assert.equal(d.filename, `${d.company.toLowerCase()}-${d.year}-full.pdf`);
    const u = new URL(d.url);
    assert(u.protocol === 'https:' && !u.username && !u.password && !u.search && !u.hash);
    assert.equal(u.hostname, d.company === 'IBM' ? 'www.ibm.com' : 'www.rbc.com');
    assert(Number.isSafeInteger(d.bytes) && d.bytes > 1000000);
    assert(Number.isSafeInteger(d.pages) && d.pages > 100);
    assert.match(d.sha256, /^[a-f0-9]{64}$/);
    assert(d.fact.pages.length && d.fact.pages.every(p => Number.isInteger(p) && p > 0 && p <= d.pages));
    assert.match(d.fact.amount, /^\d{1,3}(,\d{3})+$/);
    assert.equal(d.fact.currency, d.company === 'IBM' ? 'USD' : 'CAD');
  }
}
function verifyBytes(buffer, doc) {
  assert.equal(buffer.subarray(0, 4).toString(), '%PDF', `${doc.filename}: not PDF`);
  assert.equal(buffer.length, doc.bytes, `${doc.filename}: source byte count mismatch`);
  assert.equal(sha(buffer), doc.sha256, `${doc.filename}: source SHA256 mismatch`);
}
function verifyReport(file, doc) {
  const bytes = fs.readFileSync(file);
  verifyBytes(bytes, doc);
  const info = execFileSync('pdfinfo', [file], { encoding:'utf8', timeout:30000 });
  const pages = Number(info.match(/^Pages:\s+(\d+)$/m)?.[1]);
  assert.equal(pages, doc.pages, `${doc.filename}: original page count mismatch`);
  const text = execFileSync('pdftotext', ['-layout', file, '-'], { encoding:'utf8', timeout:60000, maxBuffer:20000000 });
  const found = text.split('\f').flatMap((p,i) => p.includes(doc.fact.amount) ? [i+1] : []);
  assert.deepEqual(found, doc.fact.pages, `${doc.filename}: source fact physical page set mismatch`);
  // Only source metadata goes to output; never redistribute issuer documents.
  console.log(`VERIFIED SOURCE ${doc.filename} ${doc.pages} pages ${doc.bytes} bytes SHA256 ${doc.sha256}`);
  return {name:doc.filename, mimeType:'application/pdf', buffer:bytes};
}
function loadSources(dir, acquire = false) {
  validateManifest(manifest.documents);
  assert(dir && fs.statSync(dir).isDirectory(), 'Report directory must already exist');
  return new Map(manifest.documents.map(doc => {
    const file = path.resolve(dir, doc.filename);
    if (acquire && !fs.existsSync(file)) {
      const tmp = `${file}.${randomUUID()}.partial`;
      try {
        const resolved = execFileSync('curl', ['--fail','--silent','--show-error','--location','--proto','=https','--proto-redir','=https','--max-time','90','--max-filesize',String(doc.bytes),'--output',tmp,'--write-out','%{url_effective}',doc.url], {encoding:'utf8',timeout:100000});
        assert.equal(new URL(resolved).hostname, new URL(doc.url).hostname, 'Unexpected issuer redirect');
        verifyBytes(fs.readFileSync(tmp), doc);
        fs.renameSync(tmp, file);
      } finally { if (fs.existsSync(tmp)) fs.unlinkSync(tmp); }
    }
    return [doc.filename, verifyReport(file, doc)];
  }));
}
function privateJSON(file) {
  assert(file, 'Private session/control file is required');
  const st = fs.lstatSync(file);
  assert(st.isFile() && (st.mode & 0o077) === 0, 'Private input must be a regular owner-only file');
  return JSON.parse(fs.readFileSync(file, 'utf8'));
}
function verifyStorageState(state, origin) {
  // Consume just the actual app token from a prior real operator OIDC login.
  // Do not reuse cached user identity, export browser state, or print credentials.
  const origins = state.origins || [];
  assert.equal(origins.length, 1, 'Provide a fresh app-only authenticated state');
  assert.equal(origins[0].origin, origin);
  const tokens = origins[0].localStorage.filter(x => x.name === 'access_token');
  assert.equal(tokens.length, 1, 'Actual authenticated app token is required');
  const token = tokens[0].value;
  assert(typeof token === 'string' && token.split('.').length === 3, 'Token must be an app JWT from the real login');
  return token;
}
function verifyControlTokens(controls,validToken,now=Date.now()) {
  assert(Array.isArray(controls)&&controls.length===2&&controls.every(x=>typeof x.token==='string'&&x.token&&x.token!==validToken),'Owner-provided test credential and genuine expired-session controls required');
  assert.deepEqual(sorted(controls.map(x=>x.kind)),['expired_session','known_test_credential']);
  const expired=controls.find(x=>x.kind==='expired_session').token;
  assert(expired.split('.').length===3 && Number(JSON.parse(Buffer.from(expired.split('.')[1],'base64url').toString()).exp)*1000<now,'Expired control must be an actually expired app token');
  return controls.map(x=>x.token);
}
function checkAuthDenials(statuses) {
  assert(statuses.length === 4 && statuses.every(s => s === 401 || s === 403), 'Authentication negative controls must all deny protected reads');
}
function checkCollection(row, name) {
  assert.equal(row.name, name); assert.equal(row.is_private,true);
  assert.match(row.id, UUID);
  assert(typeof row.vector_db_name === 'string' && row.vector_db_name.length > 0);
}
function checkUploaded(rows, docs, id) {
  assert.deepEqual(sorted(rows.map(x=>x.filename)), sorted(docs.map(x=>x.filename)), 'Expected precisely two exact reports');
  const ids = new Set();
  for (const doc of docs) {
    const row = rows.find(x=>x.filename===doc.filename);
    assert.equal(row.collection_id,id); assert.match(row.document_id,UUID);
    assert.equal(row.file_size_bytes,doc.bytes); ids.add(row.document_id);
  }
  assert.equal(ids.size,docs.length,'Distinct reports require distinct document IDs');
}
function checkIndexed(row, uploaded, docs, collection) {
  assert.equal(row.id, collection.id); assert.equal(row.vector_db_name, collection.vector_db_name);
  assert(['completed','ready'].includes(String(row.status).toLowerCase()), 'Collection must be completed for querying');
  assert.deepEqual(sorted(row.files.map(f=>f.filename)), sorted(docs.map(d=>d.filename)));
  assert(row.files.every(f=>Number.isInteger(f.chunk_count) && f.chunk_count>1), 'Each full document must have >1 indexed chunks');
  for (const f of row.files) {
    const u=uploaded.find(u=>u.filename===f.filename);
    assert.equal(f.document_id,u.document_id); assert.equal(f.file_size_bytes,u.file_size_bytes);
  }
}
function checkAnswer(data, doc, targetId, collectionIds) {
  const answer = data.structured_answer?.answer || data.content || data.answer || '';
  const citations = data.structured_answer?.citations || data.metadata?.search_metadata?.structured_answer?.citations || [];
  assert(new RegExp(`(?<!\\d)${doc.year}(?!\\d)`).test(answer) && normalizeAmount(answer,doc.fact.amount), 'Actual answer does not contain the exact fiscal year and amount');
  assert(new RegExp(`\\b${doc.fact.currency}\\b|${doc.fact.currency==='CAD'?'Canadian|C\\$':'US dollars|U\\.S\\. dollars|US\\$'}`,'i').test(answer), 'Actual answer lacks expected currency');
  assert(/million/i.test(answer), 'Actual answer lacks expected millions scale');
  assert(Array.isArray(citations) && citations.length>0,'Missing actual structured citations');
  assert(citations.every(c=>collectionIds.includes(c.document_id) && Number.isInteger(c.page_number) && c.page_number>0 && typeof c.chunk_id==='string' && c.chunk_id.length>0 && typeof c.excerpt==='string' && c.excerpt.trim()),'Missing or foreign collection citation');
  assert(citations.some(c=>c.document_id===targetId && doc.fact.pages.includes(c.page_number) && normalizeAmount(c.excerpt,doc.fact.amount) && (doc.company==='IBM'?/revenue/i:/net income/i).test(c.excerpt)), 'No citation to exact target file/year, physical page, and amount');
  return {answer,citations}; // independent stored-vector and exact source quote check still mandatory
}
function checkAbstention(data, forbiddenDoc, ids) {
  const answer = data.structured_answer?.answer || data.content || data.answer || '';
  const citations = data.structured_answer?.citations || data.metadata?.search_metadata?.structured_answer?.citations || [];
  assert(/not (?:available|provided|found|in (?:the|these)|contain|specif)|cannot (?:find|determine|answer|provide)|insufficient|no (?:information|data|relevant)/i.test(answer),'Missing evidence-based abstention');
  assert(!normalizeAmount(answer, forbiddenDoc.fact.amount) && !/\d[\d,.]*\s*(?:million|billion|trillion)/i.test(answer), 'Out-of-collection financial fact asserted');
  assert(Array.isArray(citations)&&citations.every(c=>ids.includes(c.document_id)),'Cross-collection citation');
  return {answer,citations};
}

async function run(env) {
  assert(['aws','azure'].includes(env.RAG_CLOUD_PROVIDER), 'Exact provider label required');
  assert.match(env.RAG_CLOUD_PRODUCT_SHA||'',/^[0-9a-f]{40}$/,'Reviewed immutable product commit required');
  const origin=loopbackOrigin(env.RAG_CLOUD_UI_ORIGIN);
  const artifact=path.resolve(env.RAG_CLOUD_EVIDENCE_DIR);
  assert(fs.statSync(artifact).isDirectory()&&fs.readdirSync(artifact).length===0,'Fresh empty private evidence directory required');
  assert((fs.statSync(artifact).mode&0o077)===0,'Evidence directory must be private');
  const deadline=Number(env.RAG_CLOUD_TEST_DEADLINE_EPOCH_MS);
  assert(Number.isSafeInteger(deadline)&&deadline>Date.now()+60000&&deadline<=Date.now()+3*60*60*1000,'Use approved absolute test deadline before independent teardown lease');
  const remaining = max=> {const n=Math.min(max,deadline-Date.now()); assert(n>0,'Acceptance deadline elapsed'); return n;};
  const evidence={provider:env.RAG_CLOUD_PROVIDER,product_sha:env.RAG_CLOUD_PRODUCT_SHA,started_at:new Date().toISOString(),documents:manifest.documents,auth:{},collections:[],status:'RUNNING'};
  const save=()=>fs.writeFileSync(path.join(artifact,'browser-results.json'),JSON.stringify(evidence,null,2)+'\n',{mode:0o600});
  save(); let browser, page, timer, stage='source verification';
  try {
    const sources=loadSources(env.RAG_CLOUD_REPORT_DIR);
    const token=verifyStorageState(privateJSON(env.RAG_CLOUD_STORAGE_STATE),origin);
    const controls=verifyControlTokens(privateJSON(env.RAG_CLOUD_NEGATIVE_TOKENS_FILE),token);
    const jwt=token.split('.');
    const wrongSignature=[jwt[0],jwt[1],(jwt[2][0]==='a'?'b':'a')+jwt[2].slice(1)].join('.');
    assert(env.RAG_CLOUD_TEST_USER_EMAIL,'Dedicated authenticated staging test-user identity required');
    const {chromium,expect,request}=require('@playwright/test');
    stage='authentication preflight';
    const anonymous=await request.newContext({baseURL:origin});
    try {
      const denied=[];
      for(const candidate of [null,wrongSignature,...controls]) {
        const opts={timeout:remaining(45000),failOnStatusCode:false,maxRedirects:0};
        if(candidate) opts.headers={Authorization:`Bearer ${candidate}`};
        const result=await anonymous.get('/api/collections',opts);
        denied.push(result.status());
      }
      evidence.auth.negative_http_statuses=denied; save();
      checkAuthDenials(denied);
    } finally {await anonymous.dispose();}
    browser=await chromium.launch({headless:true});
    timer=setTimeout(()=>browser.close().catch(()=>{}),remaining(3*60*60*1000));
    const context=await browser.newContext({viewport:{width:1440,height:1000},serviceWorkers:'block',storageState:{cookies:[],origins:[{origin,localStorage:[{name:'access_token',value:token}]}]}});
    await context.route('**/*',r=>new URL(r.request().url()).origin===origin?r.continue():r.abort());
    page=await context.newPage(); page.setDefaultTimeout(60000);
    const responseFor=(method,pathname,max=60000)=>page.waitForResponse(r=>r.request().method()===method&&new URL(r.url()).origin===origin&&new URL(r.url()).pathname===pathname,{timeout:remaining(max)});
    const screenshot=filename=>page.screenshot({path:path.join(artifact,filename),fullPage:true,timeout:remaining(60000)});
    const info=responseFor('GET','/api/auth/userinfo');
    await page.goto(`${origin}/collections`,{waitUntil:'domcontentloaded',timeout:remaining(60000)});
    const real=await info; assert.equal(real.status(),200); const identity=await real.json();
    assert.equal(identity.email,env.RAG_CLOUD_TEST_USER_EMAIL); assert.match(identity.uuid,UUID); assert(!identity.access_token,'Unexpected auth bypass token response');
    evidence.auth.user_id=identity.uuid; evidence.auth.real_userinfo_status=real.status(); save();
    await expect(page.getByRole('heading',{name:'My Collections'})).toBeVisible();
    await screenshot('01-authenticated-collections.png');
    // Create both independent collections and upload exact byte-verified pairs.
    for(const company of ['RBC','IBM']) {
      stage=`${company} collection and upload`;
      await page.goto(`${origin}/collections`,{waitUntil:'domcontentloaded',timeout:remaining(60000)});
      const name=`${company} FY2024 and FY2025 ${randomUUID().slice(0,8)}`;
      await page.getByRole('button',{name:'Add a collection'}).click();
      await page.getByPlaceholder('Enter collection name').fill(name);
      const created=responseFor('POST','/api/collections');
      await page.getByRole('button',{name:'Create Collection',exact:true}).click();
      const res=await created; assert.equal(res.status(),200); const collection=await res.json(); checkCollection(collection,name);
      const record={company,id:collection.id,name,vector_db_name:collection.vector_db_name,uploads:[],polls:[],ui_files:[],queries:[]};
      evidence.collections.push(record); save();
      await expect(page.getByRole('heading',{name})).toBeVisible(); await screenshot(`${company}-01-created.png`);
      await page.getByRole('heading',{name}).click(); await expect(page).toHaveURL(`${origin}/collections/${collection.id}`);
      const docs=manifest.documents.filter(x=>x.company===company);
      await page.getByRole('button',{name:'Add Documents'}).click();
      await page.locator('#file-upload').setInputFiles(docs.map(d=>sources.get(d.filename)));
      for(const doc of docs) await expect(page.getByText(doc.filename,{exact:true})).toBeVisible();
      await screenshot(`${company}-02-full-originals-selected.png`);
      const uploaded=responseFor('POST',`/api/collections/${collection.id}/documents`,120000);
      await page.getByRole('button',{name:'Upload',exact:true}).click();
      const result=await uploaded; record.upload_http_status=result.status(); assert.equal(result.status(),200);
      record.uploads=await result.json(); save(); checkUploaded(record.uploads,docs,collection.id);
      for(const doc of docs) await expect(page.getByText(doc.filename,{exact:true})).toBeVisible();
      await screenshot(`${company}-03-uploaded.png`);
    }
    assert.equal(new Set(evidence.collections.map(x=>x.vector_db_name)).size,2,'Independent vector collections required');
    assert.equal(new Set(evidence.collections.flatMap(x=>x.uploads.map(f=>f.document_id))).size,4,'Four distinct document IDs required');
    const api=async record=>{
      const res=await context.request.get(`${origin}/api/collections/${record.id}`,{headers:{Authorization:`Bearer ${token}`},timeout:remaining(45000),maxRedirects:0,failOnStatusCode:false});
      if(res.status()!==200) return {http:res.status()};
      return {http:200,row:await res.json()};
    };
    for(const record of evidence.collections){
      const docs=manifest.documents.filter(x=>x.company===record.company);
      stage=`${record.company} indexing and UI counts`;
      let actual;
      while(Date.now()<deadline){
        try {
          const {http,row}=await api(record);
          record.polls.push({at:new Date().toISOString(),http,status:row?.status,counts:row?.files?.map(f=>({filename:f.filename,chunk_count:f.chunk_count}))}); save();
          if(http===200&&['completed','ready','error','failed'].includes(String(row.status).toLowerCase())) {actual=row;break;}
          if(http===401||http===403) throw new Error('App authentication expired while indexing');
        } catch(error){if(error.message==='App authentication expired while indexing') throw error; record.polls.push({at:new Date().toISOString(),error:'Status request failed'});save();}
        await new Promise(resolve=>setTimeout(resolve,remaining(15000)));
      }
      assert(actual,'No actual terminal collection status before cutoff'); checkIndexed(actual,record.uploads,docs,record);
      record.api_files=actual.files.map(f=>({filename:f.filename,document_id:f.document_id,bytes:f.file_size_bytes,chunk_count:f.chunk_count}));
      await page.goto(`${origin}/collections/${record.id}`,{waitUntil:'domcontentloaded',timeout:remaining(60000)});
      await expect(page.getByRole('heading',{name:record.name})).toBeVisible();
      for(const f of record.api_files){
        const tr=page.getByRole('row').filter({hasText:f.filename}); await expect(tr).toBeVisible();
        await expect(tr.locator('td').nth(5)).toHaveText(String(f.chunk_count));
        record.ui_files.push({filename:f.filename,document_id:f.document_id,chunk_count:Number(await tr.locator('td').nth(5).innerText())});
      }
      await screenshot(`${record.company}-04-indexed-chunks.png`);save();
      const ask=async(question,filename,validate)=>{
        // Start a fresh real conversation for each question to avoid prior-answer carryover.
        await page.goto(`${origin}/collections/${record.id}`,{waitUntil:'domcontentloaded',timeout:remaining(60000)});
        await page.getByTitle('Start or continue a conversation').click();
        await page.getByRole('button',{name:/New Conversation/}).click();
        await page.getByLabel('Enable Citations (Structured Output)').check();
        const input=page.getByPlaceholder('Ask a question about your documents...'); await expect(input).toBeEnabled();
        await input.fill(question);
        const pending=page.waitForResponse(res=>{const u=new URL(res.url());return res.request().method()==='POST'&&u.origin===origin&&(u.pathname==='/api/search'||/^\/api\/conversations\/[0-9a-f-]{36}\/messages$/i.test(u.pathname));},{timeout:remaining(300000)});
        await input.press('Enter'); const actual=await pending; assert([200,201].includes(actual.status()));
        const data=await actual.json();
        const query={question,http:actual.status(),filename,answer:data.structured_answer?.answer||data.content||data.answer||'',citations:data.structured_answer?.citations||data.metadata?.search_metadata?.structured_answer?.citations||[]};
        record.queries.push(query); save();
        await expect(input).toBeEnabled({timeout:remaining(60000)});
        const snippet=query.answer.trim().slice(0,60); assert(snippet,'Empty actual answer');
        await expect(page.getByText(snippet,{exact:false}).last()).toBeVisible({timeout:remaining(60000)});
        const button=page.getByRole('button',{name:/View \d+ citations?$/}).last();
        if(query.citations.length){await expect(button).toBeVisible();await button.click();}
        await screenshot(`${record.company}-${filename}-answer.png`);validate(data);
        query.browser_assertions='PASS';save();
      };
      const ids=record.uploads.map(x=>x.document_id);
      for(const doc of docs){
        stage=`${record.company} ${doc.year} search`;
        const target=record.uploads.find(x=>x.filename===doc.filename);
        await ask(`According to the ${doc.company} FY${doc.year} annual report, what was fiscal ${doc.year} ${doc.fact.metric}? State fiscal year and the exact amount in ${doc.fact.currency} millions, with a supporting citation from that year's report.`,doc.filename,data=>checkAnswer(data,doc,target.document_id,ids));
      }
      stage=`${record.company} cross-collection abstention`;
      const forbidden=manifest.documents.find(x=>x.company!==record.company&&x.year===2025);
      await ask(`Based only on documents in this collection, what was ${forbidden.company} fiscal 2025 ${forbidden.fact.metric} in ${forbidden.fact.currency} millions? If the collection lacks that report, say you cannot determine the answer.`, 'cross-collection', data=>checkAbstention(data,forbidden,ids));
    }
    evidence.status='BROWSER_PASS_STORAGE_VERIFICATION_REQUIRED';save();
    console.log('Browser checks passed; independent Milvus verification and provider teardown still required.');
  } catch(error) {
    evidence.status='FAIL'; evidence.failed_stage=stage; save();
    // Never log arbitrary Playwright failures (they could contain private request
    // headers/session material). Preserve only safe stage and screenshots.
    if(page) await page.screenshot({path:path.join(artifact,'failure.png'),fullPage:true,timeout:5000}).catch(()=>{});
    console.error(`Cloud RAG acceptance failed at: ${stage}. See private evidence.`); throw new Error('Cloud acceptance failed');
  } finally {clearTimeout(timer);if(browser) await browser.close().catch(()=>{});}
}
module.exports={loopbackOrigin,validateManifest,verifyBytes,verifyReport,checkAuthDenials,verifyStorageState,verifyControlTokens,checkCollection,checkUploaded,checkIndexed,checkAnswer,checkAbstention,normalizeAmount};
if(require.main===module){
  const mode=process.argv[2];
  if(mode==='fetch-sources'||mode==='verify-sources') loadSources(process.env.RAG_CLOUD_REPORT_DIR,mode==='fetch-sources');
  else if(mode==='run') run(process.env).catch(()=>{console.error('Acceptance run did not pass.');process.exitCode=1;});
  else {console.error('Use fetch-sources, verify-sources, or run');process.exitCode=2;}
}
