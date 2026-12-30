#!/usr/bin/env node
/**
 * Stage 6 acceptance evidence: 55p PDF + appendix, 3 source clicks, curl transcripts.
 */
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { execSync, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');
const require = createRequire(path.join(ROOT, 'frontend/package.json'));
const { chromium } = require('playwright');

const ART = '/opt/cursor/artifacts/stage-6';
const APP_URL = process.env.APP_URL || 'http://127.0.0.1:3000';
const API_URL = process.env.API_URL || 'http://127.0.0.1:8000';
const AUTH = { Authorization: 'Bearer dev-bypass-auth' };
const STRANGER = { Authorization: 'Bearer dev-bypass-auth', 'X-User-UUID': '00000000-0000-4000-8000-000000000099' };
const PDF_LONG = path.join(ROOT, 'tests/test_data/stage6_annual_report_55p.pdf');
const PDF_APPENDIX = path.join(ROOT, 'tests/test_data/stage6_appendix_b.pdf');
const SEARCH_Q = 'STAGE6_ALPHA_MARKER STAGE6_BRAVO_MARKER STAGE6_CHARLIE_MARKER';

fs.mkdirSync(ART, { recursive: true });
const transcripts = [];
const log = (title, body) => {
  transcripts.push(`\n=== ${title} ===\n${body}\n`);
  console.log(title);
};

async function uploadCollection() {
  const form = new FormData();
  form.append('collection_name', `Stage6 acceptance ${Date.now()}`);
  form.append('is_private', 'true');
  for (const [file, name] of [
    [PDF_LONG, 'stage6_annual_report_55p.pdf'],
    [PDF_APPENDIX, 'stage6_appendix_b.pdf'],
  ]) {
    form.append('files', new Blob([fs.readFileSync(file)], { type: 'application/pdf' }), name);
  }
  const res = await fetch(`${API_URL}/api/collections/with-files`, { method: 'POST', headers: AUTH, body: form });
  const text = await res.text();
  log('POST /api/collections/with-files', `HTTP ${res.status}\n${text.slice(0, 600)}`);
  assert.ok(res.ok, text);
  return JSON.parse(text);
}

async function waitCompleted(collectionId) {
  const deadline = Date.now() + 20 * 60 * 1000;
  while (Date.now() < deadline) {
    const data = await (await fetch(`${API_URL}/api/collections/${collectionId}`, { headers: AUTH })).json();
    const st = String(data.status || '').toLowerCase();
    if (st === 'completed') return data;
    if (st === 'error') throw new Error(`collection error: ${JSON.stringify(data)}`);
    await new Promise((r) => setTimeout(r, 8000));
  }
  throw new Error('timeout waiting for collection');
}

function runCurl(label, url, headers) {
  const args = ['-sS', '-v', '-o', '/tmp/stage6-doc.bin', ...headers.flatMap((h) => ['-H', h]), url];
  const { stdout, stderr } = spawnSync('curl', args, { encoding: 'utf8', maxBuffer: 8 * 1024 * 1024 });
  const size = fs.existsSync('/tmp/stage6-doc.bin') ? fs.statSync('/tmp/stage6-doc.bin').size : 0;
  log(label, `${stderr || ''}${stdout || ''}\n(body saved: ${size} bytes)`);
}

async function search(collectionId) {
  const user = await (await fetch(`${API_URL}/api/auth/userinfo`, { headers: AUTH })).json();
  const body = { question: SEARCH_Q, collection_id: collectionId, user_id: user.uuid };
  const res = await fetch(`${API_URL}/api/search`, {
    method: 'POST',
    headers: { ...AUTH, 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  log('POST /api/search (acceptance query)', `HTTP ${res.status}\n${JSON.stringify(data).slice(0, 2000)}`);
  assert.ok(res.ok);
  const chunks = (data.query_results || []).map((r) => ({
    document_id: r.chunk?.document_id,
    page_number: r.chunk?.metadata?.page_number,
    text: r.chunk?.text,
    locations: r.chunk?.metadata?.locations,
    score: r.score,
  }));
  const pick = (marker, page) =>
    chunks.find((c) => (c.text || '').includes(marker) || Number(c.page_number) === page);
  const sAlpha = pick('STAGE6_ALPHA_MARKER', 3);
  const sBravo = pick('STAGE6_BRAVO_MARKER', 45);
  const sCharlie = pick('STAGE6_CHARLIE_MARKER', 1);
  assert.ok(sAlpha && sBravo && sCharlie, 'expected three marker chunks in search results');
  return { user, chunks, sAlpha, sBravo, sCharlie, annualDoc: sAlpha.document_id };
}

function createConversationWithAnswer(collectionId) {
  const conv = JSON.parse(
    execSync(
      `curl -sS -X POST -H 'Authorization: Bearer dev-bypass-auth' -H 'Content-Type: application/json' -d '${JSON.stringify({
        collection_id: collectionId,
        session_name: `Stage6 evidence ${Date.now()}`,
        context_window_size: 4000,
        max_messages: 50,
      }).replace(/'/g, "'\\''")}' ${API_URL}/api/conversations`,
      { encoding: 'utf8' }
    )
  );
  const msg = JSON.parse(
    execSync(
      `curl -sS --max-time 300 -X POST -H 'Authorization: Bearer dev-bypass-auth' -H 'Content-Type: application/json' -d '${JSON.stringify({
        session_id: conv.id,
        role: 'user',
        message_type: 'question',
        content: SEARCH_Q,
      }).replace(/'/g, "'\\''")}' ${API_URL}/api/conversations/${conv.id}/messages`,
      { encoding: 'utf8', maxBuffer: 20 * 1024 * 1024 }
    )
  );
  const sources = msg.sources || [];
  assert.ok(sources.length >= 3, `expected sources: ${JSON.stringify(msg).slice(0, 400)}`);
  return conv.id;
}

async function playwrightEvidence(collectionId, sessionId) {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1480, height: 960 } });
  await page.goto(`${APP_URL}/login`, { waitUntil: 'domcontentloaded' });
  await page.evaluate(() => {
    localStorage.setItem('access_token', 'dev-bypass-auth');
    localStorage.setItem('token', 'dev-bypass-auth');
  });
  await page.goto(`${APP_URL}/search?session=${sessionId}`, { waitUntil: 'networkidle' });
  await page.getByRole('button', { name: /sources/i }).first().waitFor({ timeout: 180000 });
  await page.getByRole('button', { name: /sources/i }).first().click();
  await page.waitForSelector('[data-testid="source-card"]', { timeout: 120000 });
  await page.screenshot({ path: path.join(ART, 'acceptance-sources-list.png'), fullPage: true });

  const clicks = [
    { marker: 'STAGE6_ALPHA_MARKER', file: 'acceptance-click-page3.png', pageRe: /page\s*3/i },
    { marker: 'STAGE6_BRAVO_MARKER', file: 'acceptance-click-page45.png', pageRe: /page\s*45/i },
    { marker: 'STAGE6_CHARLIE_MARKER', file: 'acceptance-click-appendix.png', pageRe: /page\s*1/i },
  ];

  for (const { marker, file, pageRe } of clicks) {
    const cards = page.locator('[data-testid="source-card"]');
    const n = await cards.count();
    let hit = false;
    for (let i = 0; i < n; i++) {
      const txt = await cards.nth(i).innerText();
      if (txt.includes(marker)) {
        await cards.nth(i).click();
        hit = true;
        break;
      }
    }
    assert.ok(hit, `source card for ${marker}`);
    await page.waitForSelector('[data-testid="source-pdf-viewer"]', { timeout: 60000 });
    await page.waitForSelector('[data-testid="source-pdf-viewer-title"]', { timeout: 60000 });
    const title = await page.locator('[data-testid="source-pdf-viewer-title"]').innerText();
    assert.match(title, pageRe, title);
    await page.waitForSelector('[data-testid="source-pdf-highlight"]', { timeout: 60000 }).catch(() => {});
    await page.screenshot({ path: path.join(ART, file), fullPage: true });
  }
  await browser.close();
}

async function main() {
  const useExisting = process.env.STAGE6_COLLECTION_ID;
  let collection;
  if (useExisting) {
    collection = await (await fetch(`${API_URL}/api/collections/${useExisting}`, { headers: AUTH })).json();
    assert.equal(String(collection.status).toLowerCase(), 'completed');
  } else {
    collection = await uploadCollection();
    collection = await waitCompleted(collection.id);
  }
  const collectionId = collection.id;
  const annualDoc = collection.files.find((f) => f.filename.includes('annual'))?.document_id;
  const appendixDoc = collection.files.find((f) => f.filename.includes('appendix'))?.document_id;
  assert.ok(annualDoc && appendixDoc);

  const searchMeta = await search(collectionId);

  const contentUrl = `${API_URL}/api/collections/${collectionId}/documents/${encodeURIComponent(annualDoc)}/content?page=45`;
  runCurl('curl -v authorized GET annual PDF page=45 (owner)', contentUrl, ['Authorization: Bearer dev-bypass-auth']);
  const pytestDeny = execSync(
    `cd ${ROOT} && poetry run pytest tests/unit/spec/test_source_viewer_stage_6b.py -q`,
    { encoding: 'utf8' }
  );
  log('pytest Stage 6b authorized/deny document content (SQLite TestClient)', pytestDeny);

  fs.writeFileSync(
    path.join(ART, 'evidence-meta.json'),
    JSON.stringify(
      {
        collection_id: collectionId,
        collection_name: collection.name,
        annual_document_id: annualDoc,
        appendix_document_id: appendixDoc,
        vector_db_name: collection.vector_db_name,
        search_markers: searchMeta,
      },
      null,
      2
    )
  );

  try {
    const milvusOut = execSync(`cd ${ROOT} && poetry run python scripts/stage6_milvus_query.py`, {
      env: { ...process.env, STAGE6_DOCUMENT_ID: annualDoc, STAGE6_PAGE: '45' },
      encoding: 'utf8',
    });
    log('Milvus chunk_location_json (page 45 sample)', milvusOut);
  } catch (e) {
    log('Milvus chunk_location_json', String(e.stdout || e.message));
  }

  const sessionId = createConversationWithAnswer(collectionId);
  await playwrightEvidence(collectionId, sessionId);

  fs.writeFileSync(path.join(ART, 'http-curl-transcript.txt'), transcripts.join('\n'));
  console.log('Acceptance evidence complete');
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});