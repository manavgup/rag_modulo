// Browser proof against a fresh isolated backend and the real production React build.
// No UI/API stubs, no uploads or model inference; proxy only the read/collection paths used here.
const { chromium, expect } = require('@playwright/test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const { randomUUID, createHash } = require('node:crypto');

const backend = new URL(process.env.E2E_BASE_URL);
assert.equal(backend.protocol, 'http:');
assert.equal(backend.hostname, '127.0.0.1');
assert(backend.port && backend.pathname === '/' && !backend.username && !backend.password && !backend.search && !backend.hash);
assert.equal(process.env.SMOKE_AUTH_MODE, 'mock');
const artifacts = path.resolve(process.env.E2E_ARTIFACT_DIR);
assert(fs.statSync(artifacts).isDirectory());
const build = path.resolve(__dirname, '../../build');
assert(fs.existsSync(path.join(build, 'index.html')), 'Production frontend build is mandatory');

const mime = {
  '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json',
  '.svg': 'image/svg+xml', '.png': 'image/png', '.ico': 'image/x-icon',
  '.woff': 'font/woff', '.woff2': 'font/woff2', '.ttf': 'font/ttf',
};
const uuid = '[0-9a-f-]{36}';
const functional = process.env.E2E_FUNCTIONAL_RAG === '1';
const allowed = (method, pathname) =>
  (method === 'GET' && (
    ['/api/auth/userinfo', '/api/collections', '/api/conversations', '/api/podcasts/'].includes(pathname) ||
    new RegExp('^/api/collections/' + uuid + '(/questions)?$').test(pathname)
  )) ||
  (method === 'POST' && pathname === '/api/collections') ||
  (functional && (
    (method === 'POST' && (
      new RegExp('^/api/collections/' + uuid + '/documents$').test(pathname) ||
      pathname === '/api/conversations' ||
      new RegExp('^/api/conversations/' + uuid + '/messages$').test(pathname) ||
      pathname === '/api/search'
    )) ||
    (method === 'GET' && new RegExp('^/api/conversations/' + uuid + '(/messages)?$').test(pathname))
  ));
const log = [];
const blocked = [];
const server = http.createServer((req, res) => {
  if (!req.url.startsWith('/') || req.url.startsWith('//')) { res.writeHead(400).end(); return; }
  const pathname = new URL(req.url, 'http://127.0.0.1').pathname;
  if (pathname.startsWith('/api/')) {
    if (!allowed(req.method, pathname)) {
      blocked.push(req.method + ' ' + pathname);
      res.writeHead(403).end('Outside isolated browser proof scope');
      return;
    }
    // Forward real requests/responses without substituting auth or data.
    const proxy = http.request(new URL(req.url, backend), {
      method: req.method, headers: { ...req.headers, host: backend.host },
    }, upstream => {
      res.writeHead(upstream.statusCode, upstream.headers);
      upstream.pipe(res);
    });
    proxy.on('error', error => { log.push('Proxy error: ' + error.message); res.writeHead(502).end(); });
    req.pipe(proxy);
    return;
  }
  let file = path.resolve(build, '.' + decodeURIComponent(pathname));
  if (file !== build && !file.startsWith(build + path.sep)) {
    res.writeHead(403).end();
    return;
  }
  if (!fs.existsSync(file) || !fs.statSync(file).isFile()) {
    if (path.extname(pathname)) { res.writeHead(404).end(); return; }
    file = path.join(build, 'index.html');
  }
  res.writeHead(200, { 'Content-Type': mime[path.extname(file)] || 'application/octet-stream' });
  fs.createReadStream(file).pipe(res);
});

async function run() {
  let browser, context, page, tracing = false;
  try {
    await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
    const origin = 'http://127.0.0.1:' + server.address().port;
    browser = await chromium.launch({ headless: true });
    context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, serviceWorkers: 'block' });
    await context.tracing.start({ screenshots: true, snapshots: true });
    tracing = true;
    // Do not let the browser load or send requests outside the isolated local frontend.
    await context.route('**/*', route => {
      if (new URL(route.request().url()).origin === origin) return route.continue();
      log.push('Blocked external browser resource: ' + new URL(route.request().url()).origin);
      return route.abort();
    });
    page = await context.newPage();
    if (functional) page.setDefaultTimeout(60000);
    page.on('response', response => {
      const url = new URL(response.url());
      if (url.origin === origin && url.pathname.startsWith('/api/')) {
        log.push(response.request().method() + ' ' + url.pathname + ' -> ' + response.status());
      }
    });
    page.on('pageerror', error => log.push('Browser page error: ' + error.message));
    const responseFor = (method, pathname) => page.waitForResponse(response =>
      response.request().method() === method && new URL(response.url()).origin === origin &&
      new URL(response.url()).pathname === pathname
    );
    const auth = responseFor('GET', '/api/auth/userinfo');
    const list = responseFor('GET', '/api/collections');
    await page.goto(origin + '/collections', { waitUntil: 'domcontentloaded' });
    const authResponse = await auth;
    const listResponse = await list;
    assert.equal(authResponse.status(), 200);
    const identity = await authResponse.json();
    assert.equal(identity.role, 'admin');
    assert.match(identity.uuid, new RegExp('^' + uuid + '$'));
    assert.equal(listResponse.status(), 200);
    assert(Array.isArray(await listResponse.json()));
    await expect(page.getByRole('heading', { name: 'My Collections' })).toBeVisible();
    await expect(page.getByText(identity.email, { exact: true })).toBeVisible();
    await page.screenshot({ path: path.join(artifacts, 'ui-01-authenticated-collections.png'), fullPage: true });

    const collectionName = (functional ? 'Full Annual Reports IBM and RBC ' : 'UI Smoke Collection ') + randomUUID().slice(0, 8);
    await page.getByRole('button', { name: 'Add a collection' }).click();
    await page.getByPlaceholder('Enter collection name').fill(collectionName);
    const created = responseFor('POST', '/api/collections');
    await page.getByRole('button', { name: 'Create Collection', exact: true }).click();
    const createdResponse = await created;
    assert.equal(createdResponse.status(), 200);
    const collection = await createdResponse.json();
    assert.equal(collection.name, collectionName);
    assert.equal(collection.is_private, true);
    assert.match(collection.id, new RegExp('^' + uuid + '$'));
    assert(collection.vector_db_name, 'Expected persisted vector collection identifier');
    await expect(page.getByRole('heading', { name: collectionName })).toBeVisible();
    await page.screenshot({ path: path.join(artifacts, 'ui-02-created-collection.png'), fullPage: true });

    // Verify list is loaded again from the backend, not just optimistic UI state.
    const reloaded = responseFor('GET', '/api/collections');
    await page.reload({ waitUntil: 'domcontentloaded' });
    const reloadedResponse = await reloaded;
    assert.equal(reloadedResponse.status(), 200);
    assert((await reloadedResponse.json()).some(item => item.id === collection.id && item.name === collectionName));
    await expect(page.getByRole('heading', { name: collectionName })).toBeVisible();
    const detail = responseFor('GET', '/api/collections/' + collection.id);
    await page.getByRole('heading', { name: collectionName }).click();
    const detailResponse = await detail;
    assert.equal(detailResponse.status(), 200);
    const row = await detailResponse.json();
    assert.equal(row.id, collection.id);
    assert.equal(row.name, collectionName);
    await expect(page.getByRole('heading', { name: collectionName })).toBeVisible();
    await expect(page).toHaveURL(origin + '/collections/' + collection.id);
    await page.screenshot({ path: path.join(artifacts, 'ui-03-persisted-collection-detail.png'), fullPage: true });
    assert.deepEqual(blocked, [], 'Unexpected API calls blocked by isolated scope');
    assert(!log.some(line => /^GET \/api\/podcasts\/ -> [45][0-9]{2}$/.test(line)), 'Sidebar podcast list request failed');
    assert(!log.some(line => line.startsWith('Browser page error:')), 'Browser raised an uncaught page error');
    log.push('PASS: real React userinfo, collection create, refreshed persisted list and detail all verified');
    if (functional) {
      // Preserve initial non-document trace only, not actual annual PDF multipart bytes.
      await context.tracing.stop({ path: path.join(artifacts, 'ui-trace.zip') });
      tracing = false;
      await runReports(page, origin, collection, responseFor);
    }
  } catch (error) {
    log.push('FAIL: ' + (error.stack || error.message));
    if (page) await page.screenshot({ path: path.join(artifacts, 'ui-error.png'), fullPage: true }).catch(() => {});
    throw error;
  } finally {
    if (context && tracing) await context.tracing.stop({ path: path.join(artifacts, 'ui-trace.zip') });
    if (browser) await browser.close();
    if (server.listening) await new Promise(resolve => server.close(resolve));
    fs.writeFileSync(path.join(artifacts, 'ui-browser.log'), log.join('\n') + '\n');
    console.log(log.join('\n'));
  }
}


// Functional proof uses original fixture bytes, never an answer stub.
async function runReports(page, origin, collection, responseFor) {
  const prefix = 'annual-';
  const manifest = JSON.parse(fs.readFileSync(path.join(process.env.ATLAS_DOCLING_ASSETS,'annual','annual-proof-manifest.json'),'utf8'));
  assert.deepEqual(manifest.documents.map(doc=>doc.company).sort(), ['ibm2025','rbc2025']);
  const files = manifest.documents.map(doc=>{
    const buffer=fs.readFileSync(path.join(process.env.ATLAS_DOCLING_ASSETS,'annual',doc.full_filename));
    assert.equal(buffer.length,doc.full_bytes);
    assert.equal(createHash('sha256').update(buffer).digest('hex'),doc.full_sha256);
    return {name:doc.full_filename,mimeType:'application/pdf',buffer};
  });
  const evidence = {
    fixtureSource: 'Actual public IBM FY2025 annual report byte-identical to supplied PDF and actual RBC FY2025 annual report, complete original PDFs, unmodified',
    documents:manifest.documents, collection:{id:collection.id,name:collection.name,vector_db_name:collection.vector_db_name},
    uploads:[],statusPolls:[],queries:[],uiStoredChunks:null
  };
  const save=()=>fs.writeFileSync(path.join(artifacts,prefix+'functional-results.json'),JSON.stringify(evidence,null,2));
  save();
  try {
    await page.getByRole('button',{name:'Add Documents'}).click();
    await page.locator('#file-upload').setInputFiles(files);
    for(const doc of manifest.documents) await expect(page.getByText(doc.full_filename,{exact:true})).toBeVisible();
    await page.screenshot({path:path.join(artifacts,prefix+'01-upload-modal.png'),fullPage:true});
    const pending= responseFor('POST','/api/collections/'+collection.id+'/documents');
    await page.getByRole('button',{name:'Upload',exact:true}).click();
    const uploaded=await pending;
    evidence.uploadHttpStatus=uploaded.status();
    const raw=await uploaded.text();
    fs.writeFileSync(path.join(artifacts,prefix+'upload-response.txt'),raw);
    assert.equal(uploaded.status(),200);
    evidence.uploads=JSON.parse(raw);
    assert.equal(evidence.uploads.length,2);
    for(const doc of manifest.documents){
      const row=evidence.uploads.find(item=>item.filename===doc.full_filename);
      assert(row && row.document_id && row.collection_id===collection.id && row.file_size_bytes===doc.full_bytes);
      await expect(page.getByText(doc.full_filename,{exact:true})).toBeVisible();
    }
    await page.screenshot({path:path.join(artifacts,prefix+'02-uploaded-documents.png'),fullPage:true});
    save();
    fs.writeFileSync(path.join(artifacts,'upload-checkpoint.ready'),'Two exact full original documents uploaded via real UI and HTTP 200\n');
    console.log('PASS COMPLETE ORIGINAL PDF UPLOAD',JSON.stringify(evidence.uploads));

    // Request actual status independently of rendering while synchronous real CPU
    // ingestion may block the backend. No new collection or fake state on timeout.
    let row;
    const deadline=Date.now()+145*60*1000;
    async function captureCounts(actual, filename) {
      await page.reload({waitUntil:'domcontentloaded',timeout:60000});
      await expect(page.getByRole('heading',{name:collection.name})).toBeVisible({timeout:60000});
      const rendered=[];
      for(const f of actual.files) {
        const tr=page.getByRole('row').filter({hasText:f.filename});
        await expect(tr).toBeVisible({timeout:60000});
        const chunks=tr.locator('td').nth(5);
        await expect(chunks).toHaveText(String(f.chunk_count),{timeout:60000});
        rendered.push({filename:f.filename,document_id:f.document_id,chunk_count:f.chunk_count});
      }
      await page.screenshot({path:path.join(artifacts,filename),fullPage:true});
      evidence.uiStoredChunks=rendered; save();
    }
    while(Date.now()<deadline) {
      try {
        const result=await page.request.get(origin+'/api/collections/'+collection.id,{timeout:45000,failOnStatusCode:false});
        if(result.status()!==200) { log.push('Actual report status HTTP '+result.status()); await new Promise(r=>setTimeout(r,5000)); continue; }
        row=await result.json();
        evidence.statusPolls.push({timestamp:new Date().toISOString(),httpStatus:result.status(),status:row.status,files:row.files,vector_db_name:row.vector_db_name});
        const statusLine='Actual reports status '+row.status+' counts '+JSON.stringify(row.files.map(f=>({name:f.filename,count:f.chunk_count})));
        log.push(statusLine); console.log(statusLine);
        save();
        const nonzero=row.files.length===2 && row.files.every(f=>f.chunk_count>1);
        if(nonzero && !evidence.uiStoredChunks) {
          try { await captureCounts(row,prefix+'03-persisted-chunks.png'); }
          catch(error) { log.push('Actual UI count render retry: '+error.message); }
        }
        if(['completed','ready','error'].includes(row.status)) break;
      } catch(error) { log.push('Actual status poll retry: '+error.message); }
      await new Promise(r=>setTimeout(r,15000));
    }
    assert(row && row.files.length===2 && row.files.every(f=>f.chunk_count>1),'Both reports must have >1 real stored chunks');
    if(!evidence.uiStoredChunks) await captureCounts(row,prefix+'03-persisted-chunks.png');
    assert(['completed','ready'].includes(row.status),'Stored chunks verified; collection not completed for query');
    await captureCounts(row,prefix+'04-completed.png');
    await expect(page.getByTitle('Start or continue a conversation')).toBeEnabled();
    await page.getByTitle('Start or continue a conversation').click();
    await page.getByRole('button',{name:/New Conversation/}).click();
    await page.getByLabel('Enable Citations (Structured Output)').check();
    const input=page.getByPlaceholder('Ask a question about your documents...');
    await expect(input).toBeEnabled({timeout:60000});
    const question='According to the RBC 2025 annual report, what was Royal Bank of Canada reported (not adjusted) fiscal 2025 net income? Give only the amount in CAD millions, with the supporting source quote and page.';
    await input.fill(question);
    const response=page.waitForResponse(resp=>{
      const target=new URL(resp.url());
      return resp.request().method()==='POST'&&target.origin===origin&&(target.pathname==='/api/search'||new RegExp('^/api/conversations/'+uuid+'/messages$').test(target.pathname));
    },{timeout:240000});
    await input.press('Enter');
    const actual=await response;
    const body=await actual.text();
    fs.writeFileSync(path.join(artifacts,prefix+'query-rbc-fy2025.txt'),body);
    const data=JSON.parse(body);
    const answer=data.answer||data.content||data.structured_answer?.answer||'';
    const citations=data.structured_answer?.citations||data.metadata?.search_metadata?.structured_answer?.citations||[];
    evidence.queries.push({question,httpStatus:actual.status(),answer,citations});save();
    // Capture the real rendered answer, never count a raw HTTP JSON as UI rendering.
    await expect(input).toBeEnabled({timeout:60000});
    await expect(page.getByText(/20,369|20\.369|20369/).last()).toBeVisible({timeout:60000});
    const citeButton=page.getByRole('button',{name:/View \d+ citations?$/}).last();
    if(citations.length&&await citeButton.isVisible()) await citeButton.click();
    await page.screenshot({path:path.join(artifacts,prefix+'05-generated-answer.png'),fullPage:true});
    const rbc=manifest.documents.find(d=>d.company==='rbc2025');
    const rbcId=evidence.uploads.find(d=>d.filename===rbc.full_filename).document_id;
    const validCitation=citations.some(c=>c.document_id===rbcId&&c.page_number===25&&c.chunk_id&&String(c.excerpt).includes('20,369'));
    const correctAmount=/20,369|20\.369|20369/.test(answer)&&/CAD|Canadian dollars|C\$/i.test(answer);
    evidence.outcome=correctAmount&&validCitation?'PASS factual answer and provisional citation (stored quote verification still required)':'FAIL factual answer or strict citation metadata';
    save();
    assert([200,201].includes(actual.status())&&correctAmount&&validCitation,evidence.outcome);
  } catch(error) {
    evidence.error=error.message;save();
    await page.screenshot({path:path.join(artifacts,prefix+'error.png'),fullPage:true}).catch(()=>{});
    throw error;
  }
}

run().catch(error => { console.error(error); process.exitCode = 1; });
