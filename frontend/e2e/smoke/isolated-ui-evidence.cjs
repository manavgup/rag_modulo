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

    const collectionName = (functional ? 'Atlas Transit Golden Demo ' : 'UI Smoke Collection ') + randomUUID().slice(0, 8);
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
      const failures = [];
      try { await runDataset(page, origin, collection, responseFor, false); }
      catch (error) { failures.push('Atlas: ' + error.message); log.push(failures.at(-1)); }
      // Do not record multipart annual-report uploads in the retained trace.
      await context.tracing.stop({ path: path.join(artifacts, 'ui-trace.zip') });
      tracing = false;
      try {
        await page.goto(origin + '/collections', { waitUntil: 'domcontentloaded' });
        await expect(page.getByRole('heading', { name: 'My Collections' })).toBeVisible();
        const annualName = 'Annual Report Real Excerpts ' + randomUUID().slice(0, 8);
        await page.getByRole('button', { name: 'Add a collection' }).click();
        await page.getByPlaceholder('Enter collection name').fill(annualName);
        const annualCreated = responseFor('POST', '/api/collections');
        await page.getByRole('button', { name: 'Create Collection', exact: true }).click();
        const annualResponse = await annualCreated;
        assert.equal(annualResponse.status(), 200);
        const annual = await annualResponse.json();
        assert.equal(annual.name, annualName);
        const annualDetail = responseFor('GET', '/api/collections/' + annual.id);
        await page.getByRole('heading', { name: annualName }).click();
        assert.equal((await annualDetail).status(), 200);
        await runDataset(page, origin, annual, responseFor, true);
      } catch (error) { failures.push('Annual: ' + error.message); log.push(failures.at(-1)); }
      assert.deepEqual(failures, [], 'One or more actual functional proof journeys failed');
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
async function runDataset(page, origin, collection, responseFor, annual) {
  const prefix = annual ? 'annual-' : 'rag-';
  const manifest = annual ? JSON.parse(fs.readFileSync(path.join(__dirname, 'annual-report-provenance.json'), 'utf8')) : null;
  const fixture = annual ? {
    source: 'Official RBC FY2024 and FY2025 annual reports, bounded unaltered physical-page excerpts; IBM SEC publisher transport returned HTTP403',
    pymupdf: manifest.pymupdf,
    documents: manifest.documents.map(doc => ({ ...doc, key: doc.company, filename: doc.excerpt_filename, sha256: doc.excerpt_sha256 })),
    cases: [
      { id: 'rbc-net-income-2024', question: 'According specifically to the 2024 annual report, what was Royal Bank of Canada reported (not adjusted) fiscal 2024 net income? Give only the amount in CAD millions.', kind: 'answerable',
        accepted_answers: ['CAD 16,240 million','CAD 16240 million','C$16,240 million','$16,240 million','16,240 million CAD'],
        evidence: [{ document:'rbc2024', page_number:2, quote:'16,240' }] },
      { id: 'rbc-net-income-2025', question: 'According specifically to the 2025 annual report, what was Royal Bank of Canada reported (not adjusted) fiscal 2025 net income? Give only the amount in CAD millions.', kind:'answerable',
        accepted_answers:['CAD 20,369 million','CAD 20369 million','C$20,369 million','$20,369 million','20,369 million CAD'],
        evidence:[{ document:'rbc2025',page_number:2,quote:'20,369'}] }
    ]
  } : JSON.parse(fs.readFileSync(path.join(__dirname, 'atlas-proof-fixtures.json'), 'utf8'));
  if (!annual) assert.equal(fixture.source, 'manavgup/rag_modulo#837@8081a0e4e2fd1e4e7928cc326cca639d45868474');
  const files = fixture.documents.map(doc => {
    const buffer = annual ? fs.readFileSync(path.join(process.env.ATLAS_DOCLING_ASSETS, 'annual', doc.filename)) : Buffer.from(doc.base64, 'base64');
    assert.equal(createHash('sha256').update(buffer).digest('hex'), doc.sha256);
    if (!annual) {
      assert.equal(buffer.length, doc.size);
      fs.writeFileSync(path.join(artifacts, doc.filename), buffer);
    }
    return { name: doc.filename, mimeType: 'application/pdf', buffer };
  });
  const evidence = {
    fixtureSource: fixture.source, pymupdf: fixture.pymupdf,
    documents: fixture.documents.map(({ base64, ...doc }) => doc),
    collection: { id: collection.id, name: collection.name, vector_db_name: collection.vector_db_name },
    uploads: [], statusPolls: [], queries: [],
    requestedCases: fixture.cases.map(({ id, question }) => ({ id, question })),
  };
  const save = () => fs.writeFileSync(path.join(artifacts, prefix + 'functional-results.json'), JSON.stringify(evidence, null, 2));
  save();
  try {
    await page.getByRole('button', { name: 'Add Documents' }).click();
    await page.locator('#file-upload').setInputFiles(files);
    for (const doc of fixture.documents) await expect(page.getByText(doc.filename, { exact: true })).toBeVisible();
    await page.screenshot({ path: path.join(artifacts, prefix + '01-upload-modal.png'), fullPage: true });
    const upload = responseFor('POST', '/api/collections/' + collection.id + '/documents');
    await page.getByRole('button', { name: 'Upload', exact: true }).click();
    const response = await upload;
    const rawUpload = await response.text();
    evidence.uploadHttpStatus = response.status();
    fs.writeFileSync(path.join(artifacts, prefix + 'upload-response.txt'), rawUpload);
    save();
    assert.equal(response.status(), 200, rawUpload.slice(0, 500));
    await expect(page.getByRole('heading', { name: 'Upload Documents' })).not.toBeVisible();
    evidence.uploads = JSON.parse(rawUpload);
    assert.equal(evidence.uploads.length, fixture.documents.length);
    for (const doc of fixture.documents) {
      const row = evidence.uploads.find(item => item.filename === doc.filename);
      assert(row && row.document_id && row.collection_id === collection.id, 'Missing upload identity: ' + doc.filename);
      await expect(page.getByText(doc.filename, { exact: true })).toBeVisible();
    }
    await page.screenshot({ path: path.join(artifacts, prefix + '02-uploaded-documents.png'), fullPage: true });
    save();

    // Reload real UI and wait for actual backend indexing; optimistic file badges are not evidence.
    let row;
    for (let i = 0; i < (annual ? 120 : 60); i++) {
      const detail = responseFor('GET', '/api/collections/' + collection.id);
      await page.reload({ waitUntil: 'domcontentloaded' });
      const result = await detail;
      const text = await result.text();
      assert.equal(result.status(), 200, text.slice(0, 500));
      row = JSON.parse(text);
      evidence.statusPolls.push({ timestamp: new Date().toISOString(), httpStatus: result.status(),
        status: row.status, files: row.files, vector_db_name: row.vector_db_name });
      save();
      log.push('Actual index status: ' + row.status + '; files ' + row.files.length);
      await expect(page.getByRole('heading', { name: collection.name })).toBeVisible();
      await page.screenshot({ path: path.join(artifacts, prefix + '03-index-status.png'), fullPage: true });
      if (['completed', 'ready', 'error'].includes(row.status)) break;
      await new Promise(resolve => setTimeout(resolve, 5000));
    }
    if (!row || !['completed', 'ready'].includes(row.status) ||
        row.files.length !== fixture.documents.length || !row.files.every(file => file.chunk_count > (annual ? 1 : 0))) {
      evidence.outcome = 'BLOCKED: actual collection did not complete indexing with nonzero chunks; queries not executed';
      evidence.chatButtonEnabled = await page.getByTitle('Start or continue a conversation').isEnabled();
      save();
      throw new Error(evidence.outcome + ' (status=' + (row && row.status) + ')');
    }

    // Only if real indexing passed, submit questions through the actual chat UI.
    await page.getByTitle('Start or continue a conversation').click();
    await page.getByRole('button', { name: /New Conversation/ }).click();
    await page.getByLabel('Enable Citations (Structured Output)').check();
    const failures = [];
    const normalized = value => String(value).trim().replace(/\s+/g, ' ');
    for (const c of fixture.cases) {
      const input = page.getByPlaceholder('Ask a question about your documents...');
      await expect(input).toBeEnabled({ timeout: 240000 });
      await input.fill(c.question);
      const pending = page.waitForResponse(response => {
        const target = new URL(response.url());
        return response.request().method() === 'POST' && target.origin === origin &&
          (target.pathname === '/api/search' || new RegExp('^/api/conversations/' + uuid + '/messages$').test(target.pathname));
      }, { timeout: 240000 });
      await input.press('Enter');
      const actual = await pending;
      const raw = await actual.text();
      fs.writeFileSync(path.join(artifacts, prefix + 'query-' + c.id + '.txt'), raw);
      let data;
      try { data = JSON.parse(raw); } catch { data = {}; }
      const answer = data.answer || data.content || data.structured_answer?.answer || '';
      const citations = data.structured_answer?.citations || data.metadata?.search_metadata?.structured_answer?.citations || [];
      evidence.queries.push({ case: c.id, question: c.question, httpStatus: actual.status(), answer, citations });
      save();
      await expect(input).toBeEnabled({ timeout: 240000 });
      const viewCitation = page.getByRole('button', { name: /View \d+ citations?$/ }).last();
      if (citations.length && await viewCitation.isVisible()) await viewCitation.click();
      await page.screenshot({ path: path.join(artifacts, prefix + 'query-' + c.id + '.png'), fullPage: true });
      const ids = new Map(fixture.documents.map(doc => [doc.key, evidence.uploads.find(item => item.filename === doc.filename).document_id]));
      const answerMatches = c.accepted_answers.some(expected => normalized(expected) === normalized(answer));
      const citationMatches = c.kind === 'unanswerable' ? citations.length === 0 :
        citations.length > 0 && c.evidence.every(expected => citations.some(citation =>
          citation.document_id === ids.get(expected.document) && citation.page_number === expected.page_number &&
          normalized(citation.excerpt || '').includes(normalized(expected.quote))));
      if (![200, 201].includes(actual.status()) || !answerMatches || !citationMatches) failures.push(c.id);
    }
    evidence.outcome = failures.length ? 'FAIL: incorrect/missing answer or citation: ' + failures.join(', ') : 'PASS: actual exact answer and citation cases';
    save();
    assert.deepEqual(failures, [], evidence.outcome);
  } catch (error) {
    evidence.error = error.message;
    await page.screenshot({ path: path.join(artifacts, prefix + 'error.png'), fullPage: true }).catch(() => {});
    save();
    throw error;
  }
}

run().catch(error => { console.error(error); process.exitCode = 1; });
