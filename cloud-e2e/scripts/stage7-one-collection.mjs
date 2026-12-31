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
 * 2) Follow-up "And the year before?" rewritten into a standalone IBM/2024/revenue
 *    question (must mention 2024 + IBM|revenue, must NOT contain 67,535 or answer-like
 *    `$` equality lines); answers 62,753; supporting citation from ibm-2024-full.pdf
 * 3) Broad RBC risks/earnings question — sources from different parts; click each
 * 4) Question spanning IBM and RBC — clicking sources switches documents
 * 5) Ingestion file status is completed after success; unsupported .exe upload returns HTTP 400
 * Every source click asserts the PDF viewer page and highlight, not only a screenshot.
 *
 * Evidence bookkeeping: setup/seed asks (e.g. ibm-2025-seed-for-followup-aN) are saved
 * with gated=false so final-verification does not require .passed on them.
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
  if (!rewritten) return false;
  const left = original.trim().toLowerCase();
  const right = rewritten.trim().toLowerCase();
  return Boolean(right) && right !== left;
}

function followUpRewriteAcceptable(original, rewritten, {
  priorYear = '2024',
  forbiddenAmounts = ['67,535'],
} = {}) {
  // Stronger Stage 7 gate: standalone prior-year IBM/revenue question, not an
  // answer line that leaked figures from the previous turn (run 52885023175).
  if (!rewriteHappened(original, rewritten)) return false;
  const text = String(rewritten).trim();
  const lower = text.toLowerCase();
  if (!lower.includes(String(priorYear).toLowerCase())) return false;
  if (!(/\bibm\b/.test(lower) || /revenue/.test(lower))) return false;
  for (const amount of forbiddenAmounts) {
    if (hasAmount(text, amount)) return false;
  }
  // Reject answer-like table lines: "Total revenue, 2024 = $ 67,535"
  if (/=\s*\$?\s*[\d,]/.test(text)) return false;
  return true;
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

async function assertViewerOpen(expectedDoc, expectedSource = null, _allowedPages = null) {
  // Viewer page must match the clicked source (audit4). fact.pages are optional extras only.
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
  if (sourcePages.length) {
    assert.ok(
      sourcePages.includes(pageNumber),
      `viewer opened page ${pageNumber} but clicked source expects page(s) ${sourcePages.join(',')}`,
    );
  }
  const highlight = page.getByTestId('source-pdf-highlight').first();
  await highlight.waitFor({ timeout: 60000 });
  assert.ok(await highlight.isVisible(), 'source highlight is not visible');
  const box = await highlight.boundingBox();
  assert.ok(box && box.width > 2 && box.height > 2, 'source highlight has no measurable size');
  // When the citation stores a bbox on this page, require the overlay style to reflect it.
  const loc = (expectedSource?.locations || []).find((l) => {
    const p = l?.page_no ?? l?.page_number ?? l?.page;
    return Number(p) === pageNumber && l?.bbox;
  });
  if (loc?.bbox) {
    const style = await highlight.evaluate((el) => ({
      left: parseFloat(el.style.left) || 0,
      top: parseFloat(el.style.top) || 0,
      width: parseFloat(el.style.width) || 0,
      height: parseFloat(el.style.height) || 0,
    }));
    assert.ok(style.width > 0 && style.height > 0, 'highlight style missing size for stored bbox');
    // Overlay uses PDF.js viewport coords; only require positive placement matching a real bbox.
    assert.ok(Number.isFinite(style.left) && Number.isFinite(style.top), 'highlight style missing position');
  }
  return { title, page_number: pageNumber, highlight_box: box, expected_pages: sourcePages, bbox_checked: Boolean(loc?.bbox) };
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

async function findSourceCard(accordion, { documentId, filenameHint, citation, preferPages = [] } = {}) {
  // Match by data-document-id / data-chunk-id / index — not title text (audit4).
  const cards = accordion.locator('.source-card');
  const n = await cards.count();
  const prefer = new Set((preferPages || []).map(Number).filter((p) => Number.isInteger(p) && p >= 1));
  const candidates = [];

  for (let i = 0; i < n; i += 1) {
    const card = cards.nth(i);
    const dataDoc = ((await card.getAttribute('data-document-id')) || '').toLowerCase();
    const chunk = await card.getAttribute('data-chunk-id');
    const pageAttr = await card.getAttribute('data-page-number');
    const dataName = ((await card.getAttribute('data-document-name')) || '').toLowerCase();
    const title = ((await card.locator('.source-card-title').innerText().catch(() => '')) || '').toLowerCase();
    const pageNum = pageAttr ? Number(pageAttr) : null;
    let score = 0;
    if (citation?.chunk_id && chunk && chunk === citation.chunk_id) score += 100;
    if (documentId && dataDoc === String(documentId).toLowerCase()) score += 50;
    if (prefer.has(pageNum)) score += 20;
    if (filenameHint) {
      const hint = path.basename(String(filenameHint)).toLowerCase();
      if (dataName.includes(hint) || dataName.includes(hint.replace(/\.pdf$/i, ''))) score += 10;
    }
    if (citation?.document_id && dataDoc === String(citation.document_id).toLowerCase()) score += 40;
    if (score > 0) candidates.push({ card, index: i, title: title || dataName, score, pageNum, chunk });
  }

  candidates.sort((a, b) => b.score - a.score || a.index - b.index);
  if (candidates.length) return candidates[0];

  // Last resort: citation order index when attributes are missing.
  if (citation && Number.isInteger(citation._index) && citation._index >= 0 && citation._index < n) {
    const card = cards.nth(citation._index);
    return { card, index: citation._index, title: await card.getAttribute('data-document-name') || '' };
  }
  throw new Error(
    `no source card matched documentId=${documentId || ''} chunk=${citation?.chunk_id || ''} among ${n} cards`,
  );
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

async function checkUnsupportedUpload(record) {
  const form = new FormData();
  form.append('files', new Blob(['MZ'], { type: 'application/octet-stream' }), 'malware.exe');
  const res = await fetch(`${API_URL}/api/collections/${record.id}/documents`, {
    method: 'POST',
    headers: AUTH,
    body: form,
    signal: AbortSignal.timeout(30000),
  });
  const body = await res.text();
  assert.equal(res.status, 400, `unsupported upload returned HTTP ${res.status}: ${body.slice(0, 300)}`);
  assert.match(body, /Unsupported file type/);
  results.unsupported_upload = { status: res.status, body: body.slice(0, 300) };
  save();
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
  const ingestError = current?.error_message || record.status;
  assert.equal(record.status, 'completed', `Stage 7 ingestion ended with status ${record.status}: ${ingestError}`);
  assert.equal(current.files.length, 3, 'Stage 7 collection should contain exactly three reports');
  for (const file of record.files) {
    assert.ok(file.chunk_count > 0, `${file.filename} has no indexed chunks`);
  }
  for (const row of current.files) {
    assert.equal(String(row.status || '').toLowerCase(), 'completed', `${row.filename} ingestion status is ${row.status}`);
    assert.ok(!row.error_message, `${row.filename} unexpectedly has error_message ${row.error_message}`);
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

async function askInUi(query, { searchId = null, recordMeta = null, gated = true } = {}) {
  const input = page.getByPlaceholder('Ask a question about your documents...');
  await input.waitFor();
  await input.fill(query);
  // Long local-LLM answers regularly exceed 2 minutes; keep the waiter aligned with nginx/axios (5 min).
  const answered = waitForApi('POST', /^\/api\/(search|conversations\/[0-9a-f-]{36}\/messages)$/i, 300000);
  const started = Date.now();
  await input.press('Enter');
  const data = await jsonOf(answered, 'Search');
  const seconds = Math.round((Date.now() - started) / 100) / 10;
  // Record every search response as soon as it arrives — even if a later assertion fails.
  if (searchId) {
    const files = recordMeta?.files || [];
    recordSearch({
      id: searchId,
      collection_id: recordMeta?.id || null,
      query,
      answer: String(data.content ?? data.answer ?? '').trim(),
      citations: citationsFrom(data, files),
      rewritten_question: rewrittenFrom(data),
      seconds,
      recorded_at: new Date().toISOString(),
      passed: false,
      gated,
      raw: data,
      ...(recordMeta?.extra || {}),
    });
  }
  return { data, seconds };
}

function recordSearch(partial) {
  // Upsert by id so the ASAP response record can be enriched after assertions.
  const idx = results.searches.findIndex((s) => s.id === partial.id);
  const merged = idx >= 0 ? { ...results.searches[idx], ...partial } : { ...partial };
  if (idx >= 0) results.searches[idx] = merged;
  else results.searches.push(merged);
  fs.writeFileSync(
    path.join(EVIDENCE_DIR, 'searches', `${merged.id}.json`),
    JSON.stringify(merged, null, 2),
  );
  save();
  return merged;
}

function pickSupportingCitation(citations, documentId, { amount = null, preferPages = [] } = {}) {
  const prefer = new Set((preferPages || []).map(Number));
  const forDoc = citations
    .map((c, i) => ({ ...c, _index: i }))
    .filter((c) => c.document_id === documentId);
  if (!forDoc.length) return null;
  const withAmount = amount ? forDoc.filter((c) => hasAmount(c.excerpt, amount)) : forDoc;
  const pool = withAmount.length ? withAmount : forDoc;
  pool.sort((a, b) => {
    const aPrefer = prefer.has(Number(a.page_number)) ? 1 : 0;
    const bPrefer = prefer.has(Number(b.page_number)) ? 1 : 0;
    return bPrefer - aPrefer || a._index - b._index;
  });
  return pool[0];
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
  assert.ok(
    followUpRewriteAcceptable(FOLLOW_UP, rewritten),
    `dry-run follow-up rewrite not acceptable: ${JSON.stringify(rewritten)}`,
  );
  // Reproduce run 52885023175 failure mode: answer-like rewrite with wrong amount.
  assert.equal(
    followUpRewriteAcceptable(FOLLOW_UP, 'Total revenue, 2024 = $ 67,535'),
    false,
    'answer-like rewrite with 67,535 must fail the Stage 7 gate',
  );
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
    gated: true,
  });
  // Setup seed evidence must not trip final-verification when gated=false.
  results.searches.push({
    id: 'ibm-2025-seed-for-followup-a2',
    query: docs.find((d) => d.company === 'IBM' && d.year === 2025).fact.query,
    answer: fixtureAnswer.answer,
    citations,
    passed: false,
    gated: false,
  });
  results.overall_status = 'PASSED';
  results.metadata.completed_at = new Date().toISOString();
  save();
  console.log('DRY_RUN passed — SourceItem shape, stage7 doc filter, rewrite + seed bookkeeping OK');
}

async function loadExistingCollection(collectionId, docs) {
  const current = await api(`/api/collections/${collectionId}`, 180000);
  assert.equal(String(current.status).toLowerCase(), 'completed', `reuse collection status=${current.status}`);
  const record = {
    company: 'IBM+RBC',
    id: current.id,
    name: current.name,
    vector_db_name: current.vector_db_name,
    status: String(current.status).toLowerCase(),
    files: docs.map((doc) => {
      const row = (current.files || []).find((f) => f.filename === doc.filename);
      assert.ok(row?.document_id, `reuse collection missing ${doc.filename}`);
      return {
        filename: doc.filename,
        year: doc.year,
        company: doc.company,
        document_id: row.document_id,
        bytes: row.file_size_bytes,
        chunk_count: row.chunk_count || 0,
      };
    }),
    reused: true,
  };
  results.collections = [record];
  results.collection = record;
  save();
  return record;
}

async function liveRun(docs) {
  const { chromium } = require('playwright');
  const browser = await chromium.launch();
  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
    page = await context.newPage();
    page.setDefaultTimeout(300000);

    const user = await api('/api/auth/userinfo');
    assert.ok(user.uuid, 'userinfo did not return a user id');
    results.user_id = user.uuid;
    await page.goto(`${APP_URL}/dashboard`, { waitUntil: 'domcontentloaded' });
    await page.getByText(user.email).first().waitFor();
    await screenshot('dashboard', 'RAG Modulo dashboard');

    const reuseId = process.env.STAGE7_COLLECTION_ID || '';
    const record = reuseId
      ? await loadExistingCollection(reuseId, docs)
      : await (async () => {
        const created = await createCollection();
        await checkUnsupportedUpload(created);
        await uploadReports(created, docs);
        await waitForIngestion(created);
        return created;
      })();
    await screenshot('stage7-collection', 'One collection: IBM 2024/2025 + RBC 2025');

    const ibm2025 = docs.find((d) => d.company === 'IBM' && d.year === 2025);
    const ibm2024 = docs.find((d) => d.company === 'IBM' && d.year === 2024);
    const rbc2025 = docs.find((d) => d.company === 'RBC' && d.year === 2025);
    const ibm2025File = record.files.find((f) => f.filename === ibm2025.filename);
    const ibm2024File = record.files.find((f) => f.filename === ibm2024.filename);
    const rbc2025File = record.files.find((f) => f.filename === rbc2025.filename);

    let ibm2025CheckPassed = false;
    await runCheck('ibm-2025-revenue-viewer', async () => {
      await openConversationFromCollection(record, { fresh: true });
      const { data, seconds } = await askInUi(ibm2025.fact.query, {
        searchId: 'ibm-2025',
        recordMeta: {
          id: record.id,
          files: record.files,
          extra: {
            company: 'IBM',
            year: 2025,
            filename: ibm2025.filename,
            expected_amount: ibm2025.fact.amount,
          },
        },
      });
      const answer = String(data.content ?? data.answer ?? '').trim();
      assert.ok(answerHasAmount(answer, ibm2025.fact.amount), `IBM 2025 answer missing ${ibm2025.fact.amount}: ${answer}`);
      const citations = citationsFrom(data, record.files);
      assert.ok(citations.length, 'IBM 2025 answer returned no citations');
      const supporting = pickSupportingCitation(citations, ibm2025File.document_id, {
        amount: ibm2025.fact.amount,
        preferPages: ibm2025.fact.pages || [],
      });
      assert.ok(supporting, 'no citation from ibm-2025-full.pdf');
      const shot = await screenshot('stage7-ibm-2025-answer', 'IBM 2025 revenue 67,535 with [S#] citations');
      const accordion = await openSources();
      const matched = await findSourceCard(accordion, {
        documentId: ibm2025File.document_id,
        filenameHint: ibm2025.filename,
        citation: supporting,
        preferPages: ibm2025.fact.pages || [],
      });
      const viewer = await clickSourceAndAssert(matched.card, 'ibm-2025', supporting);
      const viewerShot = await screenshot('stage7-ibm-2025-viewer', `IBM 2025 source page ${viewer.page_number} with highlight`);
      recordSearch({
        id: 'ibm-2025',
        supporting_citation: {
          chunk_id: supporting.chunk_id,
          filename: ibm2025.filename,
          page_number: supporting.page_number,
        },
        screenshot: shot,
        citations_screenshot: viewerShot,
        viewer,
        seconds,
        passed: true,
      });
      ibm2025CheckPassed = true;
      return { viewer_page: viewer.page_number };
    }, { record });

    await runCheck('followup-ibm-2024', async (attempt) => {
      // Seed IBM 2025 context on attempt 1 when the prior check failed, and on every retry.
      if (attempt > 1 || !ibm2025CheckPassed) {
        await openConversationFromCollection(record, { fresh: true });
        await askInUi(ibm2025.fact.query, {
          searchId: `ibm-2025-seed-for-followup-a${attempt}`,
          recordMeta: { id: record.id, files: record.files, extra: { filename: ibm2025.filename } },
          gated: false,
        });
      }
      const { data, seconds } = await askInUi(FOLLOW_UP, {
        searchId: 'ibm-2024-followup',
        recordMeta: {
          id: record.id,
          files: record.files,
          extra: {
            company: 'IBM',
            year: 2024,
            filename: ibm2024.filename,
            expected_amount: ibm2024.fact.amount,
          },
        },
      });
      const answer = String(data.content ?? data.answer ?? '').trim();
      let rewritten = rewrittenFrom(data);
      if (!followUpRewriteAcceptable(FOLLOW_UP, rewritten)) {
        const sessionId = new URL(page.url()).searchParams.get('session');
        if (sessionId) {
          const messages = await api(`/api/conversations/${sessionId}/messages`);
          const assistant = [...messages].reverse().find((m) => String(m.role).toLowerCase() === 'assistant');
          rewritten = rewrittenFrom(assistant || {}) || rewritten;
        }
      }
      assert.ok(followUpRewriteAcceptable(FOLLOW_UP, rewritten),
        `follow-up rewrite unacceptable: rewritten_question=${JSON.stringify(rewritten)}`);
      assert.ok(answerHasAmount(answer, ibm2024.fact.amount), `follow-up answer missing ${ibm2024.fact.amount}: ${answer}`);
      const citations = citationsFrom(data, record.files);
      const supporting = pickSupportingCitation(citations, ibm2024File.document_id, {
        amount: ibm2024.fact.amount,
        preferPages: ibm2024.fact.pages || [],
      });
      assert.ok(supporting, 'follow-up has no citation from ibm-2024-full.pdf');
      assert.ok(
        String(supporting.filename || '').includes('ibm-2024'),
        `follow-up citation must be ibm-2024, got ${supporting.filename}`,
      );
      const shot = await screenshot('stage7-followup-rewrite', 'Follow-up rewritten; IBM 2024 62,753');
      const accordion = await openSources();
      const matched = await findSourceCard(accordion, {
        documentId: ibm2024File.document_id,
        filenameHint: ibm2024.filename,
        citation: supporting,
        preferPages: ibm2024.fact.pages || [],
      });
      const viewer = await clickSourceAndAssert(matched.card, 'ibm-2024', supporting);
      await screenshot('stage7-followup-viewer', `Follow-up IBM 2024 source page ${viewer.page_number}`);
      recordSearch({
        id: 'ibm-2024-followup',
        rewritten_question: rewritten,
        supporting_citation: {
          chunk_id: supporting.chunk_id,
          filename: ibm2024.filename,
          page_number: supporting.page_number,
        },
        screenshot: shot,
        viewer,
        seconds,
        passed: true,
      });
      return { rewritten_question: rewritten, viewer_page: viewer.page_number };
    }, { record });

    await runCheck('rbc-multi-source', async () => {
      await openConversationFromCollection(record, { fresh: true });
      const query = 'What were the key risks and earnings highlights in the RBC 2025 annual report?';
      const { data, seconds } = await askInUi(query, {
        searchId: 'rbc-2025-broad',
        recordMeta: {
          id: record.id,
          files: record.files,
          extra: { company: 'RBC', year: 2025, filename: rbc2025.filename },
        },
      });
      const citations = citationsFrom(data, record.files);
      const rbcCitations = citations
        .map((c, i) => ({ ...c, _index: i }))
        .filter((c) => c.document_id === rbc2025File.document_id);
      assert.ok(rbcCitations.length >= 2, `expected ≥2 RBC citations, got ${rbcCitations.length}`);
      // Prefer distinct pages for the two clicks.
      const byPage = new Map();
      for (const c of rbcCitations) {
        const p = c.page_number;
        if (Number.isInteger(p) && !byPage.has(p)) byPage.set(p, c);
      }
      const distinct = [...byPage.values()];
      assert.ok(distinct.length >= 2, `expected RBC sources on ≥2 pages, got pages ${[...byPage.keys()]}`);
      const toClick = distinct.slice(0, 2);
      const accordion = await openSources();
      const clicked = [];
      for (let i = 0; i < toClick.length; i += 1) {
        const citation = toClick[i];
        const matched = await findSourceCard(accordion, {
          documentId: rbc2025File.document_id,
          filenameHint: rbc2025.filename,
          citation,
        });
        const viewer = await clickSourceAndAssert(matched.card, 'rbc-2025', citation);
        clicked.push(viewer);
        await screenshot(`stage7-rbc-source-${i + 1}`, `RBC source card ${i + 1} viewer page ${viewer.page_number}`);
      }
      const pages = new Set(clicked.map((c) => c.page_number));
      assert.ok(pages.size >= 2, `expected RBC sources on different pages, got ${[...pages]}`);
      recordSearch({
        id: 'rbc-2025-broad',
        supporting_citation: {
          chunk_id: toClick[0].chunk_id,
          filename: rbc2025.filename,
          page_number: toClick[0].page_number,
        },
        seconds,
        passed: true,
        viewers: clicked,
      });
      return { sources_clicked: clicked.length, viewers: clicked };
    }, { record });

    await runCheck('ibm-rbc-cross', async () => {
      await openConversationFromCollection(record, { fresh: true });
      const query = 'Compare IBM 2025 total revenue with RBC 2025 reported net income.';
      const { data, seconds } = await askInUi(query, {
        searchId: 'ibm-rbc-cross',
        recordMeta: { id: record.id, files: record.files, extra: { company: 'IBM+RBC' } },
      });
      const answer = String(data.content ?? data.answer ?? '').trim();
      const citations = citationsFrom(data, record.files);
      const ibmCitation = pickSupportingCitation(citations, ibm2025File.document_id, {
        amount: ibm2025.fact.amount,
        preferPages: ibm2025.fact.pages || [],
      }) || citations.find((c) => c.document_id === ibm2025File.document_id);
      const rbcCitation = pickSupportingCitation(citations, rbc2025File.document_id, {
        amount: rbc2025.fact.amount,
        preferPages: rbc2025.fact.pages || [],
      }) || citations.find((c) => c.document_id === rbc2025File.document_id);
      assert.ok(ibmCitation, 'cross-doc response missing an IBM source');
      assert.ok(rbcCitation, 'cross-doc response missing an RBC source');
      const accordion = await openSources();
      await screenshot('stage7-cross-answer', 'Cross-doc answer with IBM and RBC sources');
      assert.ok(answer.length > 0, 'cross-document answer was empty');
      const ibmCard = await findSourceCard(accordion, {
        documentId: ibm2025File.document_id,
        filenameHint: ibm2025.filename,
        citation: ibmCitation,
      });
      const rbcCard = await findSourceCard(accordion, {
        documentId: rbc2025File.document_id,
        filenameHint: rbc2025.filename,
        citation: rbcCitation,
      });
      const viewers = {};
      viewers.ibm = await clickSourceAndAssert(ibmCard.card, 'ibm', ibmCitation);
      await screenshot('stage7-cross-doc-1', `Cross-collection IBM source page ${viewers.ibm.page_number}`);
      viewers.rbc = await clickSourceAndAssert(rbcCard.card, 'rbc', rbcCitation);
      await screenshot('stage7-cross-doc-2', `Cross-collection RBC source page ${viewers.rbc.page_number} (document switch)`);
      assert.notEqual(
        viewers.ibm.title,
        viewers.rbc.title,
        'clicking IBM then RBC sources did not switch documents',
      );
      recordSearch({
        id: 'ibm-rbc-cross',
        supporting_citation: {
          chunk_id: ibmCitation.chunk_id,
          filename: ibmCitation.filename,
          page_number: ibmCitation.page_number,
        },
        seconds,
        passed: true,
        ibm_viewer: viewers.ibm,
        rbc_viewer: viewers.rbc,
      });
      return { ibm_viewer: viewers.ibm, rbc_viewer: viewers.rbc };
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
