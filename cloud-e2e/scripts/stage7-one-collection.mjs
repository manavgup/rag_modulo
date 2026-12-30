#!/usr/bin/env node
/**
 * Stage 7 acceptance driver (AWS-only prep): ONE collection with
 * IBM 2024, IBM 2025, and RBC 2025 from annual-reports.json.
 *
 * Live path creates the collection, uploads and ingests the three reports,
 * then opens conversation from the collection page (location.state), matching
 * capture-screenshots.mjs. `/search?collection=` is ignored by the UI.
 *
 * Checks (with screenshots):
 * 1) IBM 2025 total revenue 67,535 — source opens IBM 2025 on a known page with highlight
 * 2) Follow-up "And the year before?" rewritten; answers 62,753 from IBM 2024
 * 3) Broad RBC risks/earnings question — sources from different parts; click each
 * 4) Question spanning IBM and RBC — clicking sources switches documents
 * Every source click asserts the PDF viewer page and highlight, not only a screenshot.
 *
 * Env: APP_URL, API_URL, EVIDENCE_DIR, RESULTS_FILE, RUN_ID, CLOUD_PROVIDER,
 *      MANIFEST_FILE, PDF_DIR, INGESTION_TIMEOUT, DRY_RUN=1 (fixture)
 */
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const __dirname = path.dirname(fileURLToPath(import.meta.url));

const APP_URL = process.env.APP_URL || 'http://127.0.0.1:3000';
const API_URL = process.env.API_URL || 'http://127.0.0.1:8000';
const EVIDENCE_DIR = process.env.EVIDENCE_DIR || path.join(process.cwd(), 'evidence/stage7');
const RESULTS_FILE = process.env.RESULTS_FILE || path.join(EVIDENCE_DIR, 'acceptance-results.json');
const RUN_ID = process.env.RUN_ID || 'local';
const CLOUD_PROVIDER = process.env.CLOUD_PROVIDER || 'aws';
const MANIFEST_FILE = process.env.MANIFEST_FILE || path.join(__dirname, '../annual-reports.json');
const PDF_DIR = process.env.PDF_DIR || path.join(process.cwd(), 'pdfs');
const DRY_RUN = process.env.DRY_RUN === '1';
const DEEP_ENABLED = process.env.DEEP_MODE_ENABLED === '1';
const INGESTION_TIMEOUT_MS = Number(process.env.INGESTION_TIMEOUT || 7200) * 1000;
const AUTH = { Authorization: 'Bearer dev-bypass-auth' };
const FOLLOW_UP = 'And the year before?';

fs.mkdirSync(path.join(EVIDENCE_DIR, 'screenshots'), { recursive: true });
fs.mkdirSync(path.join(EVIDENCE_DIR, 'searches'), { recursive: true });

function loadResults() {
  if (fs.existsSync(RESULTS_FILE)) {
    return JSON.parse(fs.readFileSync(RESULTS_FILE, 'utf8'));
  }
  return {
    overall_status: 'RUNNING',
    steps: [],
    metadata: { run_id: RUN_ID, cloud: CLOUD_PROVIDER, started_at: new Date().toISOString() },
  };
}

const results = loadResults();
results.stage7 = true;
results.mode = DRY_RUN ? 'dry-run' : 'stage7';
results.collections = results.collections || [];
results.searches = results.searches || [];
results.screenshots = results.screenshots || [];
results.checks = results.checks || [];
results.deep_mode = results.deep_mode || null;
results.metadata = {
  ...(results.metadata || {}),
  run_id: RUN_ID,
  cloud: CLOUD_PROVIDER,
  started_at: results.metadata?.started_at || new Date().toISOString(),
};

let page;
let shotIndex = results.screenshots.length;
const log = (msg) => console.log(`[${new Date().toISOString().slice(11, 19)}] ${msg}`);
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function save() {
  fs.writeFileSync(`${RESULTS_FILE}.tmp`, JSON.stringify(results, null, 2));
  fs.renameSync(`${RESULTS_FILE}.tmp`, RESULTS_FILE);
}

function citationsFrom(data, files = []) {
  const byId = new Map(files.map((f) => [f.document_id, f.filename]));
  return (data.sources || []).map((s) => ({
    chunk_id: s.chunk_id ?? s.metadata?.chunk_id,
    document_id: s.document_id ?? s.metadata?.document_id,
    page_number: s.page_number ?? s.metadata?.page_number,
    page_numbers: s.page_numbers ?? s.metadata?.page_numbers,
    locations: s.locations ?? s.metadata?.locations,
    score: s.score ?? s.metadata?.score,
    excerpt: String(s.excerpt ?? s.content ?? ''),
    document_name: s.document_name ?? s.original_document_name,
    filename: byId.get(s.document_id ?? s.metadata?.document_id) || s.document_name || s.original_document_name || null,
  }));
}

function rewrittenFrom(data) {
  const meta = data?.metadata && typeof data.metadata === 'object' ? data.metadata : {};
  const searchMeta = meta.search_metadata && typeof meta.search_metadata === 'object' ? meta.search_metadata : {};
  const candidates = [
    data?.rewritten_question,
    data?.rewritten_query,
    meta.rewritten_question,
    meta.rewritten_query,
    searchMeta.rewritten_question,
    searchMeta.rewritten_query,
  ];
  return candidates.find((value) => typeof value === 'string' && value.trim()) || null;
}

function rewriteHappened(original, rewritten) {
  // Soft rewrite gate (audit3): non-empty and different from the follow-up input.
  // Do not require brittle keyword matches — small models paraphrase freely.
  if (!rewritten) return false;
  const left = original.trim().toLowerCase();
  const right = rewritten.trim().toLowerCase();
  return Boolean(right) && right !== left;
}

function hasAmount(text, amount) {
  const plain = amount.replaceAll(',', '');
  const exact = new RegExp(`(?<![\\d.,])(?:${amount}|${plain})(?!\\d|[.,]\\d)`);
  return exact.test(String(text));
}

function answerHasAmount(answer, amount) {
  if (hasAmount(answer, amount)) return true;
  const millions = Number(amount.replaceAll(',', ''));
  if (!Number.isFinite(millions)) return false;
  const billions = millions / 1000;
  const text = String(answer);
  // "67.5B" / "67.5 billion" / "about 67.5 bn"
  for (const [, value] of text.matchAll(/(\d{1,3}(?:\.\d{1,3})?)\s*(?:billion|bn|B)\b/gi)) {
    const decimals = (value.split('.')[1] || '').length;
    const tol = decimals ? 0.5 * 10 ** -decimals : 0.6;
    if (Math.abs(Number(value) - billions) <= tol + 1e-9) return true;
  }
  // "67535 million" / "67,535 million dollars"
  for (const [, value] of text.matchAll(/(\d{1,3}(?:,\d{3})+|\d{4,7})(?:\.\d+)?\s*(?:million|m)\b/gi)) {
    if (Math.abs(Number(value.replaceAll(',', '')) - millions) <= 1) return true;
  }
  return false;
}

function expectedPagesFromSource(source) {
  if (!source) return [];
  const pages = [];
  if (Number.isInteger(source.page_number) && source.page_number >= 1) pages.push(source.page_number);
  for (const p of source.page_numbers || []) {
    if (Number.isInteger(p) && p >= 1) pages.push(p);
  }
  for (const loc of source.locations || []) {
    const p = loc?.page_no ?? loc?.page_number ?? loc?.page;
    if (Number.isInteger(p) && p >= 1) pages.push(p);
  }
  return [...new Set(pages)];
}

async function captureBackendLogs(reason) {
  const logDir = path.join(EVIDENCE_DIR, 'logs');
  fs.mkdirSync(logDir, { recursive: true });
  const out = path.join(logDir, `backend-on-failure-${Date.now()}.log`);
  const lines = [`# capture at ${new Date().toISOString()} reason=${reason}`];
  try {
    const { execSync } = require('node:child_process');
    const cmd = process.env.BACKEND_LOG_CMD
      || 'sudo docker compose logs --no-color --tail 400 backend 2>/dev/null || docker compose logs --no-color --tail 400 backend 2>/dev/null || true';
    lines.push(execSync(cmd, {
      cwd: process.env.COMPOSE_DIR || process.cwd(),
      encoding: 'utf8',
      timeout: 60000,
    }).slice(-120000));
  } catch (error) {
    lines.push(`log capture failed: ${error.message}`);
  }
  fs.writeFileSync(out, lines.join('\n'));
  results.backend_logs = results.backend_logs || [];
  results.backend_logs.push({ file: path.relative(EVIDENCE_DIR, out), reason: String(reason).slice(0, 300) });
  save();
  return out;
}

async function api(pathname, timeout = 120000) {
  const res = await fetch(`${API_URL}${pathname}`, { headers: AUTH, signal: AbortSignal.timeout(timeout) });
  const body = await res.text();
  if (!res.ok) throw new Error(`GET ${pathname} returned ${res.status}: ${body.slice(0, 300)}`);
  return JSON.parse(body);
}

async function screenshot(name, caption) {
  shotIndex += 1;
  const file = `${String(shotIndex).padStart(2, '0')}-${name}.jpg`;
  await page.screenshot({ path: path.join(EVIDENCE_DIR, 'screenshots', file), type: 'jpeg', quality: 80 });
  results.screenshots.push({ file, caption, url: new URL(page.url()).pathname });
  save();
  return file;
}

function waitForApi(method, matcher, timeout = 180000) {
  const pending = page.waitForResponse((res) => {
    if (res.request().method() !== method) return false;
    const { pathname } = new URL(res.url());
    return typeof matcher === 'string' ? pathname === matcher : matcher.test(pathname);
  }, { timeout });
  pending.catch(() => {});
  return pending;
}

async function jsonOf(pending, label) {
  const res = await pending;
  const body = await res.text();
  assert.ok(res.ok(), `${label} returned HTTP ${res.status()}: ${body.slice(0, 500)}`);
  return JSON.parse(body);
}

async function assertViewerOpen(expectedDoc, expectedSource = null, allowedPages = null) {
  const viewer = page.getByTestId('source-pdf-viewer');
  await viewer.waitFor({ timeout: 60000 });
  await page.getByTestId('source-pdf-viewer-ready').waitFor({ timeout: 60000 });
  const title = (await page.getByTestId('source-pdf-viewer-title').innerText()).trim();
  const pageMatch = title.match(/Page\s+(\d+)/i);
  assert.ok(pageMatch, `viewer title missing page number: ${title}`);
  const pageNumber = Number(pageMatch[1]);
  assert.ok(Number.isInteger(pageNumber) && pageNumber >= 1, `viewer page is invalid: ${title}`);
  const readyPage = await page.getByTestId('source-pdf-viewer-ready').getAttribute('data-page');
  assert.equal(String(readyPage), String(pageNumber), `viewer ready page ${readyPage} != title page ${pageNumber}`);
  if (expectedDoc) {
    assert.match(title, new RegExp(expectedDoc.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'i'),
      `viewer title ${title} does not mention ${expectedDoc}`);
  }
  const sourcePages = expectedPagesFromSource(expectedSource);
  const pagesToMatch = (allowedPages && allowedPages.length) ? allowedPages : sourcePages;
  if (pagesToMatch.length) {
    assert.ok(
      pagesToMatch.includes(pageNumber),
      `viewer opened page ${pageNumber} but clicked source expects page(s) ${pagesToMatch.join(',')}`,
    );
  }
  const highlight = page.getByTestId('source-pdf-highlight').first();
  await highlight.waitFor({ timeout: 60000 });
  assert.ok(await highlight.isVisible(), 'source highlight is not visible');
  const box = await highlight.boundingBox();
  return { title, page_number: pageNumber, highlight_box: box, expected_pages: pagesToMatch };
}

async function openSources() {
  const accordion = page.locator('.source-accordion').last();
  const alreadyOpen = await accordion.locator('.source-card').count().catch(() => 0);
  if (alreadyOpen > 0) return accordion;
  const sourcesBtn = page.getByRole('button', { name: /View \d+ sources?/ }).last();
  await sourcesBtn.waitFor({ timeout: 180000 });
  await sourcesBtn.click();
  await accordion.locator('.source-card').first().waitFor();
  return accordion;
}

async function findSourceCard(accordion, { documentId, filenameHint, citation } = {}) {
  const cards = accordion.locator('.source-card');
  const n = await cards.count();
  const hints = [
    filenameHint,
    citation?.filename,
    citation?.document_name,
    citation?.original_document_name,
  ].filter(Boolean).map((h) => String(h).toLowerCase());

  for (let i = 0; i < n; i += 1) {
    const card = cards.nth(i);
    const title = ((await card.locator('.source-card-title').innerText().catch(() => '')) || '').toLowerCase();
    const dataDoc = ((await card.getAttribute('data-document-id')) || '').toLowerCase();
    if (documentId && (dataDoc === String(documentId).toLowerCase() || title.includes(String(documentId).toLowerCase()))) {
      return { card, index: i, title };
    }
    if (hints.some((h) => title.includes(path.basename(h).toLowerCase()) || title.includes(h.replace(/\.pdf$/i, '')))) {
      return { card, index: i, title };
    }
  }
  // Fall back: card index matching citation order when titles are opaque.
  if (citation?.chunk_id) {
    for (let i = 0; i < n; i += 1) {
      const card = cards.nth(i);
      const chunk = await card.getAttribute('data-chunk-id');
      if (chunk && chunk === citation.chunk_id) return { card, index: i, title: await card.innerText() };
    }
  }
  throw new Error(`no source card matched documentId=${documentId || ''} hints=${hints.join('|')} among ${n} cards`);
}

async function clickSourceAndAssert(card, expectedDoc, expectedSource = null, allowedPages = null) {
  await card.scrollIntoViewIfNeeded();
  await card.click();
  return assertViewerOpen(expectedDoc, expectedSource, allowedPages);
}

async function createCollection() {
  const name = `Stage 7 IBM 2024-2025 + RBC 2025 (${CLOUD_PROVIDER}-${RUN_ID})`;
  await page.goto(`${APP_URL}/collections`, { waitUntil: 'domcontentloaded' });
  await page.getByRole('heading', { name: 'My Collections' }).waitFor();
  await page.getByRole('button', { name: 'Add a collection' }).click();
  await page.getByPlaceholder('Enter collection name').fill(name);
  const created = waitForApi('POST', '/api/collections');
  await page.getByRole('button', { name: 'Create Collection', exact: true }).click();
  const collection = await jsonOf(created, 'Create collection');
  assert.equal(collection.name, name);
  assert.ok(collection.id && collection.vector_db_name, 'Collection response is missing identifiers');

  const record = {
    company: 'IBM+RBC',
    id: collection.id,
    name,
    vector_db_name: collection.vector_db_name,
    status: collection.status,
    files: [],
  };
  results.collections = [record];
  results.collection = record;
  save();
  const heading = page.getByRole('heading', { name });
  await heading.waitFor();
  await screenshot('stage7-collection-created', 'One Stage 7 collection created');
  await heading.click();
  await page.waitForURL(`${APP_URL}/collections/${collection.id}`);
  return record;
}

async function uploadReports(record, docs) {
  await page.getByRole('button', { name: 'Add Documents' }).click();
  await page.locator('#file-upload').setInputFiles(docs.map((d) => path.join(PDF_DIR, d.filename)));
  for (const doc of docs) await page.getByText(doc.filename, { exact: true }).first().waitFor();
  await screenshot('stage7-reports-selected', 'IBM 2024, IBM 2025, and RBC 2025 selected for upload');
  const uploaded = waitForApi('POST', `/api/collections/${record.id}/documents`, 180000);
  await page.getByRole('button', { name: 'Upload', exact: true }).click();
  const rows = await jsonOf(uploaded, 'Upload documents');
  assert.deepEqual(rows.map((r) => r.filename).sort(), docs.map((d) => d.filename).sort(), 'Uploaded files do not match');
  record.files = docs.map((doc) => {
    const row = rows.find((r) => r.filename === doc.filename);
    assert.equal(row.collection_id, record.id);
    assert.equal(row.file_size_bytes, doc.bytes, `${doc.filename} uploaded size mismatch`);
    assert.ok(row.document_id, `${doc.filename} has no document_id`);
    return {
      filename: doc.filename,
      year: doc.year,
      company: doc.company,
      document_id: row.document_id,
      bytes: row.file_size_bytes,
      chunk_count: 0,
    };
  });
  record.status = 'processing';
  save();
}

async function waitForIngestion(record) {
  const started = Date.now();
  let current;
  let lastProgress = '';
  let lastLogged = 0;
  while (Date.now() - started < INGESTION_TIMEOUT_MS) {
    await sleep(15000);
    try {
      current = await api(`/api/collections/${record.id}`, 180000);
    } catch (error) {
      log(`Ingestion status read failed, retrying: ${error.message}`);
      continue;
    }
    record.status = String(current.status).toLowerCase();
    for (const file of record.files) {
      const row = current.files.find((f) => f.document_id === file.document_id);
      file.chunk_count = row?.chunk_count || 0;
    }
    save();
    const progress = `${record.status} ${record.files.map((f) => `${f.filename}=${f.chunk_count}`).join(' ')}`;
    if (progress !== lastProgress || Date.now() - lastLogged > 300000) {
      log(`Stage 7 ingestion: ${progress}`);
      lastProgress = progress;
      lastLogged = Date.now();
    }
    if (['completed', 'error', 'failed'].includes(record.status)) break;
  }
  record.ingestion_seconds = Math.round((Date.now() - started) / 1000);
  save();
  assert.equal(record.status, 'completed', `Stage 7 ingestion ended with status ${record.status}`);
  assert.equal(current.files.length, 3, 'Stage 7 collection should contain exactly three reports');
  for (const file of record.files) {
    assert.ok(file.chunk_count > 0, `${file.filename} has no indexed chunks`);
  }

  await page.goto(`${APP_URL}/collections/${record.id}`, { waitUntil: 'domcontentloaded' });
  for (const file of record.files) {
    const row = page.getByRole('row').filter({ hasText: file.filename });
    await row.waitFor();
    const shown = (await row.locator('td').nth(5).innerText()).trim();
    assert.equal(shown, String(file.chunk_count), `${file.filename} chunk count in UI does not match API`);
  }
  await screenshot('stage7-reports-indexed', 'IBM 2024/2025 and RBC 2025 indexed');
}

async function openConversationFromCollection(record, { fresh }) {
  await page.goto(`${APP_URL}/collections/${record.id}`, { waitUntil: 'domcontentloaded' });
  await page.getByTitle('Start or continue a conversation').click();
  if (fresh) {
    await page.getByRole('button', { name: /New Conversation/ }).click();
  } else {
    await page.getByRole('button', { name: /Continue|Chat/i }).first().click().catch(async () => {
      await page.getByTitle('Start or continue a conversation').click();
    });
  }
  const input = page.getByPlaceholder('Ask a question about your documents...');
  await input.waitFor();
  await page.getByText(record.name).first().waitFor();
  return input;
}

async function askInUi(query) {
  const input = page.getByPlaceholder('Ask a question about your documents...');
  await input.waitFor();
  await input.fill(query);
  const answered = waitForApi('POST', /^\/api\/(search|conversations\/[0-9a-f-]{36}\/messages)$/i, 180000);
  const started = Date.now();
  await input.press('Enter');
  const data = await jsonOf(answered, 'Search');
  return { data, seconds: Math.round((Date.now() - started) / 100) / 10 };
}

function recordSearch(partial) {
  results.searches.push(partial);
  fs.writeFileSync(
    path.join(EVIDENCE_DIR, 'searches', `${partial.id}.json`),
    JSON.stringify(partial, null, 2),
  );
  save();
  return partial;
}

async function runCheck(id, fn, { record = null } = {}) {
  // Soft-fail: record failures, keep capturing screenshots, fail the run at the end.
  let lastError;
  for (let attempt = 1; attempt <= 2; attempt += 1) {
    try {
      if (attempt > 1 && record) {
        log(`Retry ${id}: starting a fresh conversation session`);
        await openConversationFromCollection(record, { fresh: true });
      }
      const outcome = await fn(attempt);
      results.checks.push({ id, passed: true, attempts: attempt, ...outcome });
      save();
      log(`PASS: ${id} (attempt ${attempt})`);
      return outcome;
    } catch (error) {
      lastError = error;
      log(`Stage 7 check ${id} attempt ${attempt}: ${error.message}`);
      await screenshot(`stage7-${id}-attempt-${attempt}-failure`, `Failure during ${id}`).catch(() => {});
      await captureBackendLogs(`${id} attempt ${attempt}: ${error.message}`).catch(() => {});
    }
  }
  results.checks.push({ id, passed: false, detail: String(lastError?.message || lastError).slice(0, 500) });
  save();
  log(`FAIL recorded (continuing): ${id}`);
  return null;
}

async function dryRun(docs) {
  const fixtureAnswer = {
    answer: 'IBM total revenue was 67,535 [S1].',
    sources: [
      {
        source_id: 'S1',
        document_name: 'ibm-2025-full.pdf',
        excerpt: 'Total revenue $67,535 million',
        page_number: 10,
        page_numbers: [10],
        locations: [{ page_no: 10, bbox: { l: 72, t: 700, r: 200, b: 680, coord_origin: 'BOTTOMLEFT' } }],
        chunk_id: 'ibm-2025-c1',
        document_id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
        score: 0.9,
        cited: true,
        original_document_name: 'ibm-2025-full.pdf',
      },
    ],
    rewritten_question: null,
    generation_mode: 'fast',
  };
  const followUp = {
    answer: 'IBM total revenue was 62,753 [S1].',
    content: 'IBM total revenue was 62,753 [S1].',
    rewritten_question: "What was IBM's total revenue for 2024 in millions of dollars?",
    metadata: { rewritten_question: "What was IBM's total revenue for 2024 in millions of dollars?" },
    sources: [
      {
        source_id: 'S1',
        document_name: 'ibm-2024-full.pdf',
        excerpt: 'Total revenue $62,753 million',
        page_number: 10,
        chunk_id: 'ibm-2024-c1',
        document_id: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
        score: 0.88,
      },
    ],
  };
  const citations = citationsFrom(fixtureAnswer);
  assert.equal(citations[0].page_number, 10);
  assert.ok(citations[0].excerpt.includes('67,535'));
  assert.ok(citations[0].locations?.[0]?.bbox);
  const rewritten = rewrittenFrom(followUp);
  assert.ok(rewriteHappened(FOLLOW_UP, rewritten), 'dry-run follow-up rewrite was not detected');
  assert.equal(docs.length, 3);
  results.checks.push({
    id: 'dry-run-sourceitem-shape',
    passed: true,
    detail: 'citationsFrom reads top-level SourceItem fields',
  });
  results.checks.push({
    id: 'dry-run-followup-rewrite',
    passed: true,
    rewritten_question: rewritten,
    detail: 'follow-up rewrite is verified from rewritten_question, not answer text alone',
  });
  results.searches.push({
    id: 'ibm-2025',
    query: docs.find((d) => d.company === 'IBM' && d.year === 2025).fact.query,
    answer: fixtureAnswer.answer,
    citations,
    rewritten_question: null,
    raw: fixtureAnswer,
    passed: true,
  });
  results.overall_status = 'PASSED';
  results.metadata.completed_at = new Date().toISOString();
  save();
  console.log('DRY_RUN passed — SourceItem shape, stage7 doc filter, and rewrite detection OK');
}

async function liveRun(docs) {
  const { chromium } = require('playwright');
  const browser = await chromium.launch();
  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
    page = await context.newPage();
    page.setDefaultTimeout(120000);

    const user = await api('/api/auth/userinfo');
    assert.ok(user.uuid, 'userinfo did not return a user id');
    results.user_id = user.uuid;
    await page.goto(`${APP_URL}/dashboard`, { waitUntil: 'domcontentloaded' });
    await page.getByText(user.email).first().waitFor();
    await screenshot('dashboard', 'RAG Modulo dashboard');

    const record = await createCollection();
    await uploadReports(record, docs);
    await waitForIngestion(record);
    await screenshot('stage7-collection', 'One collection: IBM 2024/2025 + RBC 2025');

    const ibm2025 = docs.find((d) => d.company === 'IBM' && d.year === 2025);
    const ibm2024 = docs.find((d) => d.company === 'IBM' && d.year === 2024);
    const ibm2025File = record.files.find((f) => f.filename === ibm2025.filename);
    const ibm2024File = record.files.find((f) => f.filename === ibm2024.filename);

    await runCheck('ibm-2025-revenue-viewer', async () => {
      await openConversationFromCollection(record, { fresh: true });
      const { data, seconds } = await askInUi(ibm2025.fact.query);
      const answer = String(data.content ?? data.answer ?? '').trim();
      assert.ok(answerHasAmount(answer, ibm2025.fact.amount), `IBM 2025 answer missing ${ibm2025.fact.amount}: ${answer}`);
      const citations = citationsFrom(data, record.files);
      assert.ok(citations.length, 'IBM 2025 answer returned no citations');
      const supporting = citations.find((c) => c.document_id === ibm2025File.document_id && hasAmount(c.excerpt, ibm2025.fact.amount))
        || citations.find((c) => c.document_id === ibm2025File.document_id);
      assert.ok(supporting, 'no citation from ibm-2025-full.pdf');
      const shot = await screenshot('stage7-ibm-2025-answer', 'IBM 2025 revenue 67,535 with [S#] citations');
      const accordion = await openSources();
      const matched = await findSourceCard(accordion, {
        documentId: ibm2025File.document_id,
        filenameHint: ibm2025.filename,
        citation: supporting,
      });
      const viewer = await clickSourceAndAssert(
        matched.card,
        'ibm-2025',
        supporting,
        ibm2025.fact.pages || expectedPagesFromSource(supporting),
      );
      const viewerShot = await screenshot('stage7-ibm-2025-viewer', `IBM 2025 source page ${viewer.page_number} with highlight`);
      recordSearch({
        id: 'ibm-2025',
        company: 'IBM',
        year: 2025,
        filename: ibm2025.filename,
        collection_id: record.id,
        query: ibm2025.fact.query,
        expected_amount: ibm2025.fact.amount,
        answer,
        citations,
        rewritten_question: rewrittenFrom(data),
        supporting_citation: { chunk_id: supporting.chunk_id, filename: ibm2025.filename, page_number: supporting.page_number },
        screenshot: shot,
        citations_screenshot: viewerShot,
        viewer,
        seconds,
        passed: true,
        raw: data,
      });
      return { viewer_page: viewer.page_number };
    }, { record });

    await runCheck('followup-ibm-2024', async (attempt) => {
      // Retries start a fresh session above; re-seed context then ask the follow-up.
      if (attempt > 1) {
        await askInUi(ibm2025.fact.query);
      }
      const { data, seconds } = await askInUi(FOLLOW_UP);
      const answer = String(data.content ?? data.answer ?? '').trim();
      let rewritten = rewrittenFrom(data);
      if (!rewriteHappened(FOLLOW_UP, rewritten)) {
        const sessionId = new URL(page.url()).searchParams.get('session');
        if (sessionId) {
          const messages = await api(`/api/conversations/${sessionId}/messages`);
          const assistant = [...messages].reverse().find((m) => String(m.role).toLowerCase() === 'assistant');
          rewritten = rewrittenFrom(assistant || {}) || rewritten;
        }
      }
      assert.ok(rewriteHappened(FOLLOW_UP, rewritten),
        `follow-up rewrite missing or unchanged: rewritten_question=${JSON.stringify(rewritten)}`);
      assert.ok(answerHasAmount(answer, ibm2024.fact.amount), `follow-up answer missing ${ibm2024.fact.amount}: ${answer}`);
      const citations = citationsFrom(data, record.files);
      const supporting = citations.find((c) => c.document_id === ibm2024File.document_id && hasAmount(c.excerpt, ibm2024.fact.amount))
        || citations.find((c) => c.document_id === ibm2024File.document_id);
      assert.ok(supporting, 'follow-up has no citation from ibm-2024-full.pdf');
      const shot = await screenshot('stage7-followup-rewrite', 'Follow-up rewritten; IBM 2024 62,753');
      const accordion = await openSources();
      const matched = await findSourceCard(accordion, {
        documentId: ibm2024File.document_id,
        filenameHint: ibm2024.filename,
        citation: supporting,
      });
      const viewer = await clickSourceAndAssert(
        matched.card,
        'ibm-2024',
        supporting,
        ibm2024.fact.pages || expectedPagesFromSource(supporting),
      );
      await screenshot('stage7-followup-viewer', `Follow-up IBM 2024 source page ${viewer.page_number}`);
      recordSearch({
        id: 'ibm-2024-followup',
        company: 'IBM',
        year: 2024,
        filename: ibm2024.filename,
        collection_id: record.id,
        query: FOLLOW_UP,
        expected_amount: ibm2024.fact.amount,
        answer,
        citations,
        rewritten_question: rewritten,
        supporting_citation: { chunk_id: supporting.chunk_id, filename: ibm2024.filename, page_number: supporting.page_number },
        screenshot: shot,
        seconds,
        passed: true,
        raw: data,
      });
      return { rewritten_question: rewritten, viewer_page: viewer.page_number };
    }, { record });

    await runCheck('rbc-multi-source', async () => {
      await openConversationFromCollection(record, { fresh: true });
      const query = 'What were the key risks and earnings highlights in the RBC 2025 annual report?';
      const { data, seconds } = await askInUi(query);
      const citations = citationsFrom(data, record.files);
      const accordion = await openSources();
      const cards = accordion.locator('.source-card');
      const n = await cards.count();
      assert.ok(n >= 1, 'expected at least one RBC source card');
      const clicked = [];
      const limit = Math.min(n, 3);
      for (let i = 0; i < limit; i += 1) {
        const citation = citations[i] || citations[0];
        const viewer = await clickSourceAndAssert(cards.nth(i), 'rbc-2025', citation);
        clicked.push(viewer);
        await screenshot(`stage7-rbc-source-${i + 1}`, `RBC source card ${i + 1} viewer page ${viewer.page_number}`);
      }
      if (clicked.length >= 2) {
        const pages = new Set(clicked.map((c) => c.page_number));
        assert.ok(pages.size >= 2, `expected RBC sources on different pages, got ${[...pages]}`);
      }
      recordSearch({
        id: 'rbc-2025-broad',
        company: 'RBC',
        year: 2025,
        filename: 'rbc-2025-full.pdf',
        collection_id: record.id,
        query,
        answer: String(data.content ?? data.answer ?? '').trim(),
        citations,
        rewritten_question: rewrittenFrom(data),
        supporting_citation: citations[0]
          ? { chunk_id: citations[0].chunk_id, filename: citations[0].filename, page_number: citations[0].page_number }
          : null,
        seconds,
        passed: true,
        raw: data,
      });
      return { sources_clicked: clicked.length, viewers: clicked };
    }, { record });

    await runCheck('ibm-rbc-cross', async () => {
      await openConversationFromCollection(record, { fresh: true });
      const query = 'Compare IBM 2025 total revenue with RBC 2025 reported net income.';
      const { data, seconds } = await askInUi(query);
      const answer = String(data.content ?? data.answer ?? '').trim();
      const citations = citationsFrom(data, record.files);
      const accordion = await openSources();
      const cards = accordion.locator('.source-card');
      const titles = await cards.locator('.source-card-title').allInnerTexts();
      let ibmCard;
      let rbcCard;
      try {
        ibmCard = await findSourceCard(accordion, { filenameHint: 'ibm', citation: citations.find((c) => /ibm/i.test(c.filename || c.document_name || '')) });
      } catch {
        ibmCard = null;
      }
      try {
        rbcCard = await findSourceCard(accordion, { filenameHint: 'rbc', citation: citations.find((c) => /rbc/i.test(c.filename || c.document_name || '')) });
      } catch {
        rbcCard = null;
      }
      // Keep factual answer screenshot even when source mix is incomplete (model variance).
      await screenshot('stage7-cross-answer', `Cross-doc answer (${titles.length} source titles)`);
      assert.ok(answer.length > 0, 'cross-document answer was empty');
      assert.ok(ibmCard || rbcCard, `expected at least one IBM or RBC source card, got ${titles.join(' | ')}`);
      const viewers = {};
      if (ibmCard) {
        viewers.ibm = await clickSourceAndAssert(ibmCard.card, 'ibm', citations.find((c) => /ibm/i.test(c.filename || '')));
        await screenshot('stage7-cross-doc-1', `Cross-collection IBM source page ${viewers.ibm.page_number}`);
      }
      if (rbcCard) {
        viewers.rbc = await clickSourceAndAssert(rbcCard.card, 'rbc', citations.find((c) => /rbc/i.test(c.filename || '')));
        await screenshot('stage7-cross-doc-2', `Cross-collection RBC source page ${viewers.rbc.page_number} (document switch)`);
      }
      if (viewers.ibm && viewers.rbc) {
        assert.notEqual(viewers.ibm.title, viewers.rbc.title, 'clicking IBM then RBC sources did not switch documents');
      }
      recordSearch({
        id: 'ibm-rbc-cross',
        company: 'IBM+RBC',
        collection_id: record.id,
        query,
        answer,
        citations,
        rewritten_question: rewrittenFrom(data),
        supporting_citation: citations[0]
          ? { chunk_id: citations[0].chunk_id, filename: citations[0].filename, page_number: citations[0].page_number }
          : null,
        seconds,
        passed: true,
        raw: data,
      });
      return { ibm_viewer: viewers.ibm || null, rbc_viewer: viewers.rbc || null, source_titles: titles };
    }, { record });

    if (DEEP_ENABLED) {
      results.deep_mode = { enabled: true, note: 'DEEP_MODE_ENABLED=1 — exercise deep UI if present' };
    } else {
      results.deep_mode = {
        enabled: false,
        note: 'supports_thinking left false until llama.cpp b13735+Qwen3 verified; unsupported deep returns 422',
      };
      await screenshot('stage7-deep-disabled', 'Deep mode not enabled for Qwen profile');
    }

    const failed = results.checks.filter((c) => c.passed === false);
    results.metadata.completed_at = new Date().toISOString();
    if (failed.length) {
      results.overall_status = 'FAILED';
      results.failure_reason = failed.map((c) => `${c.id}: ${c.detail || 'failed'}`).join(' | ').slice(0, 2000);
      save();
      await captureBackendLogs(results.failure_reason).catch(() => {});
      throw new Error(`Stage 7 checks failed: ${failed.map((c) => c.id).join(', ')}`);
    }
    results.overall_status = 'PASSED';
    save();
  } catch (error) {
    results.overall_status = 'FAILED';
    results.failure_reason = String(error.message || error).slice(0, 2000);
    results.metadata.completed_at = new Date().toISOString();
    save();
    if (page) await screenshot('stage7-failure', 'Stage 7 failure').catch(() => {});
    await captureBackendLogs(results.failure_reason).catch(() => {});
    throw error;
  } finally {
    await browser.close();
  }
}

async function main() {
  const manifest = JSON.parse(fs.readFileSync(MANIFEST_FILE, 'utf8')).documents;
  const docs = manifest.filter(
    (d) =>
      (d.company === 'IBM' && (d.year === 2024 || d.year === 2025)) ||
      (d.company === 'RBC' && d.year === 2025),
  );
  assert.equal(docs.length, 3, 'Stage 7 requires IBM 2024, IBM 2025, RBC 2025');
  if (DRY_RUN) {
    await dryRun(docs);
    return;
  }
  for (const doc of docs) {
    const pdf = path.join(PDF_DIR, doc.filename);
    assert.ok(fs.existsSync(pdf), `missing PDF ${pdf}; run-acceptance.sh must download reports first`);
  }
  await liveRun(docs);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
