// Browser proof against a fresh isolated backend and the real production React build.
// No UI/API stubs, no uploads or model inference; proxy only the read/collection paths used here.
const { chromium, expect } = require('@playwright/test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const { randomUUID } = require('node:crypto');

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
const allowed = (method, pathname) =>
  (method === 'GET' && (
    ['/api/auth/userinfo', '/api/collections', '/api/conversations', '/api/podcasts/'].includes(pathname) ||
    new RegExp('^/api/collections/' + uuid + '(/questions)?$').test(pathname)
  )) ||
  (method === 'POST' && pathname === '/api/collections');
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
  let browser, context, page;
  try {
    await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
    const origin = 'http://127.0.0.1:' + server.address().port;
    browser = await chromium.launch({ headless: true });
    context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, serviceWorkers: 'block' });
    await context.tracing.start({ screenshots: true, snapshots: true });
    // Do not let the browser load or send requests outside the isolated local frontend.
    await context.route('**/*', route => {
      if (new URL(route.request().url()).origin === origin) return route.continue();
      log.push('Blocked external browser resource: ' + new URL(route.request().url()).origin);
      return route.abort();
    });
    page = await context.newPage();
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

    const collectionName = 'UI Smoke Collection ' + randomUUID().slice(0, 8);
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
  } catch (error) {
    log.push('FAIL: ' + (error.stack || error.message));
    if (page) await page.screenshot({ path: path.join(artifacts, 'ui-error.png'), fullPage: true }).catch(() => {});
    throw error;
  } finally {
    if (context) await context.tracing.stop({ path: path.join(artifacts, 'ui-trace.zip') });
    if (browser) await browser.close();
    if (server.listening) await new Promise(resolve => server.close(resolve));
    fs.writeFileSync(path.join(artifacts, 'ui-browser.log'), log.join('\n') + '\n');
    console.log(log.join('\n'));
  }
}

run().catch(error => { console.error(error); process.exitCode = 1; });
