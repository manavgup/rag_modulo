#!/usr/bin/env node
/**
 * Stage 6 end-to-end UI evidence on local stack (6c branch).
 */
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');
const require = createRequire(path.join(ROOT, 'frontend/package.json'));
const { chromium } = require('playwright');
const ART = '/opt/cursor/artifacts/stage-6';
const APP_URL = process.env.APP_URL || 'http://127.0.0.1:3000';
const API_URL = process.env.API_URL || 'http://127.0.0.1:8000';
const PDF = path.join(ROOT, 'tests/test_data/multi_page_timing.pdf');
const AUTH_OWNER = {
  Authorization: 'Bearer dev-bypass-auth',
};
const STRANGER_UUID = '00000000-0000-4000-8000-000000000099';

fs.mkdirSync(ART, { recursive: true });

const transcripts = [];

function logTranscript(title, body) {
  transcripts.push(`\n=== ${title} ===\n${body}\n`);
  console.log(title);
}

async function apiUploadCollection() {
  const buf = fs.readFileSync(PDF);
  const form = new FormData();
  form.append('collection_name', `Stage6 evidence ${Date.now()}`);
  form.append('is_private', 'true');
  form.append('files', new Blob([buf], { type: 'application/pdf' }), 'multi_page_timing.pdf');
  const res = await fetch(`${API_URL}/api/collections/with-files`, {
    method: 'POST',
    headers: AUTH_OWNER,
    body: form,
  });
  const text = await res.text();
  logTranscript(
    'curl-equivalent: POST /api/collections/with-files (owner)',
    `HTTP/${res.status}\n${text.slice(0, 800)}`
  );
  assert.ok(res.ok);
  return JSON.parse(text);
}

async function waitCollectionReady(collectionId) {
  const deadline = Date.now() + 15 * 60 * 1000;
  while (Date.now() < deadline) {
    const res = await fetch(`${API_URL}/api/collections/${collectionId}`, { headers: AUTH_OWNER });
    const data = await res.json();
    if (data.status === 'completed' || data.status === 'COMPLETED') return data;
    await new Promise((r) => setTimeout(r, 5000));
  }
  throw new Error('collection not completed in time');
}

async function getFiles(collectionId) {
  const res = await fetch(`${API_URL}/api/collections/${collectionId}`, { headers: AUTH_OWNER });
  return (await res.json()).documents || [];
}

async function runSearch(collectionId) {
  const user = await (await fetch(`${API_URL}/api/auth/userinfo`, { headers: AUTH_OWNER })).json();
  const body = {
    question: 'What does timing fixture page 2 say about Cloud E2E?',
    collection_id: collectionId,
    user_id: user.uuid,
  };
  const res = await fetch(`${API_URL}/api/search`, {
    method: 'POST',
    headers: { ...AUTH_OWNER, 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const text = await res.text();
  logTranscript('POST /api/search', `HTTP/${res.status}\n${text.slice(0, 1200)}`);
  assert.ok(res.ok);
  return JSON.parse(text);
}

async function curlDocumentContent(collectionId, documentId, headers, label) {
  const url = `${API_URL}/api/collections/${collectionId}/documents/${encodeURIComponent(documentId)}/content?page=2`;
  const res = await fetch(url, { headers });
  const buf = Buffer.from(await res.arrayBuffer());
  const ctype = res.headers.get('content-type') || '';
  logTranscript(
    label,
    `> GET ${url}\n< HTTP ${res.status}\n< Content-Type: ${ctype}\n< Content-Length: ${buf.length}\nbody[0:4]=${buf.slice(0, 4).toString()}`
  );
  return res.status;
}

async function main() {
  const collection = await apiUploadCollection();
  await waitCollectionReady(collection.id);
  const docs = await getFiles(collection.id);
  const documentId = docs[0]?.document_id || docs[0]?.id;
  assert.ok(documentId, 'missing document_id');

  const search = await runSearch(collection.id);
  const sources = search.sources?.length
    ? search.sources
    : (search.query_results || []).map((r) => ({
        document_name: 'src',
        content: r.chunk?.text,
        metadata: { ...r.chunk?.metadata, document_id: r.chunk?.document_id, score: r.score },
      }));
  assert.ok(sources?.length, 'no sources in search response');
  const page2 = sources.find((s) => Number(s.metadata?.page_number) === 2) || sources[0];
  assert.ok(String(page2.content).toLowerCase().includes('page 2'), 'expected page 2 chunk in sources');

  await curlDocumentContent(collection.id, documentId, AUTH_OWNER, 'Authorized GET document content (owner)');
  const denyStatus = await curlDocumentContent(
    collection.id,
    documentId,
    { Authorization: 'Bearer dev-bypass-auth', 'X-User-UUID': STRANGER_UUID },
    'Unauthorized GET document content (stranger X-User-UUID)'
  );
  assert.ok(denyStatus === 404 || denyStatus === 403, `expected deny, got ${denyStatus}`);

  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  await page.goto(`${APP_URL}/login`, { waitUntil: 'domcontentloaded' });
  await page.evaluate(() => localStorage.setItem('token', 'dev-bypass-auth'));
  await page.goto(`${APP_URL}/search`, { waitUntil: 'networkidle' });
  await page.getByPlaceholder(/ask|question|search/i).first().fill('What does timing fixture page 2 say?');
  // select collection if dropdown exists
  const collSelect = page.locator('select').first();
  if (await collSelect.count()) {
    await collSelect.selectOption({ label: collection.name }).catch(() => collSelect.selectOption(collection.id));
  }
  const searchBtn = page.getByRole('button', { name: /search|send|ask/i }).first();
  await searchBtn.click();
  await page.getByText(/page 2/i).first().waitFor({ timeout: 120000 });
  await page.getByRole('button', { name: /sources/i }).first().click();
  await page.waitForSelector('[data-testid="source-card"]', { timeout: 60000 });
  await page.screenshot({ path: path.join(ART, 'ui-sources-list.png'), fullPage: true });

  const cards = page.locator('[data-testid="source-card"]');
  const count = await cards.count();
  let clicked = false;
  for (let i = 0; i < count; i++) {
    const card = cards.nth(i);
    const txt = await card.innerText();
    if (/page\s*2/i.test(txt)) {
      await card.click();
      clicked = true;
      break;
    }
  }
  if (!clicked) await cards.first().click();
  await page.waitForSelector('[data-testid="source-pdf-viewer"]', { timeout: 60000 });
  await page.waitForSelector('[data-testid="source-pdf-highlight"]', { timeout: 60000 });
  await page.screenshot({ path: path.join(ART, 'ui-pdf-viewer-highlight.png'), fullPage: true });
  const pageLabel = await page.locator('.source-pdf-viewer-title').innerText();
  assert.match(pageLabel, /page\s*2/i, `viewer title should show page 2: ${pageLabel}`);
  await browser.close();

  fs.writeFileSync(path.join(ART, 'http-curl-transcript.txt'), transcripts.join('\n'));
  fs.writeFileSync(
    path.join(ART, 'evidence-meta.json'),
    JSON.stringify(
      {
        collection_id: collection.id,
        document_id: documentId,
        vector_db_name: collection.vector_db_name,
        page2_chunk: page2,
      },
      null,
      2
    )
  );
  console.log('UI evidence captured');
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});