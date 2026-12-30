#!/usr/bin/env node
// Drives the deployed RAG Modulo UI end to end and records evidence.
// Creates the IBM and RBC collections, uploads both annual reports into each,
// waits for ingestion, asks a question about every report, and verifies the
// answer and its citations. Exits non-zero on any failure.

import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');
const provenance = require('./search-provenance.js');

const {
  APP_URL,
  API_URL,
  EVIDENCE_DIR,
  RESULTS_FILE,
  MANIFEST_FILE,
  PDF_DIR,
  CLOUD_PROVIDER,
  RUN_ID,
} = process.env;
const INGESTION_TIMEOUT_MS = Number(process.env.INGESTION_TIMEOUT || 7200) * 1000;
const AUTH = { Authorization: 'Bearer dev-bypass-auth' };
const COMPANIES = ['IBM', 'RBC'];

const manifest = JSON.parse(fs.readFileSync(MANIFEST_FILE, 'utf8')).documents;
const results = JSON.parse(fs.readFileSync(RESULTS_FILE, 'utf8'));
results.collections = [];
results.searches = [];
results.screenshots = [];

let stage = 'browser-start';
let page;
let shotIndex = 0;

const log = (msg) => console.log(`[${new Date().toISOString().slice(11, 19)}] ${msg}`);
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function save() {
  fs.writeFileSync(`${RESULTS_FILE}.tmp`, JSON.stringify(results, null, 2));
  fs.renameSync(`${RESULTS_FILE}.tmp`, RESULTS_FILE);
}

let stepStarted = Date.now();
function stepDone(name, status = 'PASSED') {
  const seconds = Math.round((Date.now() - stepStarted) / 1000);
  stepStarted = Date.now();
  results.steps.push({ name, status, at: new Date().toISOString(), seconds });
  save();
  log(`${status === 'PASSED' ? 'PASS' : 'FAIL'}: ${name} (${seconds}s)`);
}

async function api(pathname, timeout = 120000) {
  const res = await fetch(`${API_URL}${pathname}`, { headers: AUTH, signal: AbortSignal.timeout(timeout) });
  const body = await res.text();
  if (!res.ok) throw new Error(`GET ${pathname} returned ${res.status}: ${body.slice(0, 300)}`);
  return JSON.parse(body);
}

async function apiPost(pathname, payload, timeout = 180000) {
  const res = await fetch(`${API_URL}${pathname}`, {
    method: 'POST',
    headers: { ...AUTH, 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
    signal: AbortSignal.timeout(timeout),
  });
  const body = await res.text();
  if (!res.ok) throw new Error(`POST ${pathname} returned ${res.status}: ${body.slice(0, 500)}`);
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

function waitForApi(method, matcher, timeout = 120000) {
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

function hasAmount(text, amount) {
  const plain = amount.replaceAll(',', '');
  const exact = new RegExp(`(?<![\\d.,])(?:${amount}|${plain})(?!\\d|[.,]\\d)`);
  return exact.test(String(text));
}

function answerHasAmount(answer, amount) {
  if (hasAmount(answer, amount)) return true;
  // Accept the same figure restated in billions, e.g. "$62.8 billion".
  const billions = Number(amount.replaceAll(',', '')) / 1000;
  const matches = String(answer).matchAll(/(\d{1,3}\.\d{1,3})\s*(?:billion|bn|B)\b/gi);
  for (const [, value] of matches) {
    const decimals = value.split('.')[1].length;
    if (Math.abs(Number(value) - billions) <= 0.5 * 10 ** -decimals + 1e-9) return true;
  }
  return false;
}

function citationsFrom(data, files) {
  const byId = new Map(files.map((f) => [f.document_id, f.filename]));
  const raw = data.sources?.length
    ? data.sources.map((s) => ({
      chunk_id: s.metadata?.chunk_id,
      document_id: s.metadata?.document_id,
      page_number: s.metadata?.page_number,
      score: s.metadata?.score,
      excerpt: s.content,
    }))
    : (data.query_results || []).filter((r) => r.chunk).map((r) => ({
      chunk_id: r.chunk.chunk_id,
      document_id: r.chunk.document_id,
      page_number: r.chunk.metadata?.page_number,
      score: r.score ?? r.chunk.score,
      excerpt: r.chunk.text,
    }));
  return raw.map((c) => ({ ...c, filename: byId.get(c.document_id) || null, excerpt: String(c.excerpt || '') }));
}

async function createCollection(company) {
  stage = `${company}-create-collection`;
  const name = `${company} Annual Reports 2024-2025 (${CLOUD_PROVIDER}-${RUN_ID})`;
  await page.goto(`${APP_URL}/collections`, { waitUntil: 'domcontentloaded' });
  await page.getByRole('heading', { name: 'My Collections' }).waitFor();
  await page.getByRole('button', { name: 'Add a collection' }).click();
  await page.getByPlaceholder('Enter collection name').fill(name);
  const created = waitForApi('POST', '/api/collections');
  await page.getByRole('button', { name: 'Create Collection', exact: true }).click();
  const collection = await jsonOf(created, 'Create collection');
  assert.equal(collection.name, name);
  assert.ok(collection.id && collection.vector_db_name, 'Collection response is missing identifiers');

  const record = { company, id: collection.id, name, vector_db_name: collection.vector_db_name, status: collection.status, files: [] };
  results.collections.push(record);
  save();
  const heading = page.getByRole('heading', { name });
  await heading.waitFor();
  await screenshot(`${company.toLowerCase()}-collection-created`, `${company} collection created`);
  await heading.click();
  await page.waitForURL(`${APP_URL}/collections/${collection.id}`);
  stepDone(stage);
  return record;
}

async function uploadReports(record, docs) {
  stage = `${record.company}-upload`;
  await page.getByRole('button', { name: 'Add Documents' }).click();
  await page.locator('#file-upload').setInputFiles(docs.map((d) => path.join(PDF_DIR, d.filename)));
  for (const doc of docs) await page.getByText(doc.filename, { exact: true }).first().waitFor();
  await screenshot(`${record.company.toLowerCase()}-reports-selected`, `${record.company} 2024 and 2025 reports selected for upload`);
  const uploaded = waitForApi('POST', `/api/collections/${record.id}/documents`, 180000);
  await page.getByRole('button', { name: 'Upload', exact: true }).click();
  const rows = await jsonOf(uploaded, 'Upload documents');
  assert.deepEqual(rows.map((r) => r.filename).sort(), docs.map((d) => d.filename).sort(), 'Uploaded files do not match');
  record.files = docs.map((doc) => {
    const row = rows.find((r) => r.filename === doc.filename);
    assert.equal(row.collection_id, record.id);
    assert.equal(row.file_size_bytes, doc.bytes, `${doc.filename} uploaded size mismatch`);
    assert.ok(row.document_id, `${doc.filename} has no document_id`);
    return { filename: doc.filename, year: doc.year, document_id: row.document_id, bytes: row.file_size_bytes, chunk_count: 0 };
  });
  record.status = 'processing';
  save();
  stepDone(stage);
}

async function waitForIngestion(record) {
  stage = `${record.company}-ingestion`;
  const started = Date.now();
  let current;
  let lastProgress = '';
  let lastLogged = 0;
  while (Date.now() - started < INGESTION_TIMEOUT_MS) {
    await sleep(15000);
    try {
      // Ingestion occupies the backend event loop, so status reads can stall.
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
      log(`${record.company} ingestion: ${progress}`);
      lastProgress = progress;
      lastLogged = Date.now();
    }
    if (['completed', 'error', 'failed'].includes(record.status)) break;
  }
  record.ingestion_seconds = Math.round((Date.now() - started) / 1000);
  save();
  assert.equal(record.status, 'completed', `${record.company} ingestion ended with status ${record.status}`);
  assert.equal(current.files.length, 2, `${record.company} collection should contain exactly two reports`);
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
  await screenshot(`${record.company.toLowerCase()}-reports-indexed`, `${record.company} reports indexed`);
  stepDone(stage);
}

async function askQuestion(record, doc) {
  stage = `${doc.company}-${doc.year}-search`;
  const target = record.files.find((f) => f.filename === doc.filename);
  const query = doc.fact.query;
  const search = {
    company: doc.company,
    year: doc.year,
    filename: doc.filename,
    collection_id: record.id,
    query,
    expected_amount: doc.fact.amount,
    currency: doc.fact.currency,
    metric: doc.fact.metric,
    passed: false,
    attempts: 0,
    citations: [],
  };
  results.searches.push(search);
  save();

  let problems = [];
  let sessionId = null;
  for (let attempt = 1; attempt <= 2; attempt += 1) {
    search.attempts = attempt;
    await page.goto(`${APP_URL}/collections/${record.id}`, { waitUntil: 'domcontentloaded' });
    await page.getByTitle('Start or continue a conversation').click();
    await page.getByRole('button', { name: /New Conversation/ }).click();
    const input = page.getByPlaceholder('Ask a question about your documents...');
    await input.waitFor();
    await page.getByText(record.name).first().waitFor();
    await input.fill(query);
    const answered = waitForApi('POST', /^\/api\/(search|conversations\/[0-9a-f-]{36}\/messages)$/i, 180000);
    const started = Date.now();
    await input.press('Enter');
    let data;
    try {
      data = await jsonOf(answered, 'Search');
      sessionId = new URL((await answered).url()).pathname.split('/')[3] || null;
    } catch (error) {
      problems = [error.message.slice(0, 500)];
      search.problems = problems;
      save();
      log(`${doc.company} ${doc.year} search attempt ${attempt}: ${problems[0]}`);
      continue;
    }
    search.seconds = Math.round((Date.now() - started) / 100) / 10;
    search.answer = String(data.content ?? data.answer ?? '').trim();
    search.citations = citationsFrom(data, record.files);
    search.chunk_provenance = provenance.provenanceFromResponse(data);

    problems = [];
    if (!search.answer) problems.push('empty answer');
    if (!answerHasAmount(search.answer, doc.fact.amount)) problems.push(`answer does not contain ${doc.fact.amount}`);
    if (!search.citations.length) problems.push('no citations returned');
    if (search.citations.some((c) => !c.filename)) problems.push('citation from outside this collection');
    if (search.citations.some((c) => !Number.isInteger(c.page_number) || c.page_number < 1 || !c.excerpt.trim())) {
      problems.push('citation missing page number or excerpt');
    }
    if (search.citations.some((c) => !c.chunk_id)) problems.push('citation missing chunk_id');
    const fromTarget = search.citations.filter((c) => c.document_id === target.document_id);
    if (!fromTarget.length) problems.push(`no citation from ${doc.filename}`);
    else if (fromTarget.length * 2 < search.citations.length) {
      problems.push(`only ${fromTarget.length} of ${search.citations.length} citations come from ${doc.filename}`);
    }
    const onFactPage = (c) => doc.fact.pages.some((p) => p >= c.page_number && p <= c.page_number + 2);
    const supporting = fromTarget.find((c) => hasAmount(c.excerpt, doc.fact.amount) && onFactPage(c));
    if (!supporting) problems.push(`no citation from ${doc.filename} on a fact page contains ${doc.fact.amount}`);
    problems.push(...provenance.validatePrimarySearch(search));
    provenance.annotateCitationRoles(search);
    search.supporting_citation = supporting
      ? { chunk_id: supporting.chunk_id, filename: supporting.filename, page_number: supporting.page_number }
      : null;
    search.target_citations = fromTarget.length;
    search.passed = problems.length === 0;
    search.problems = problems;
    save();
    log(`${doc.company} ${doc.year} search attempt ${attempt}: ${search.passed ? 'ok' : problems.join('; ')}`);
    if (search.passed) break;
  }

  if (sessionId && search.citations.length) {
    // The chat page reloads the session while the answer is pending, which can drop messages.
    // Reopen the stored conversation so the question and answer are both shown.
    await page.goto(`${APP_URL}/search?session=${sessionId}`, { waitUntil: 'domcontentloaded' });
    await page.getByText(query, { exact: true }).first().waitFor();
  }
  const sourcesButton = page.getByRole('button', { name: /View \d+ sources?$/ }).last();
  if (search.citations.length) {
    await sourcesButton.waitFor();
    if (search.passed && search.answer.includes(doc.fact.amount)) {
      await page.getByText(doc.fact.amount).first().waitFor();
    }
    await sourcesButton.scrollIntoViewIfNeeded();
    const asked = page.getByText(query, { exact: true }).last();
    if (await asked.count()) await asked.scrollIntoViewIfNeeded({ timeout: 5000 }).catch(() => {});
  }
  search.screenshot = await screenshot(`${doc.company.toLowerCase()}-${doc.year}-answer`, `${doc.company} ${doc.year} search answer`);
  if (search.citations.length) {
    await sourcesButton.click();
    const accordion = page.locator('.source-accordion').last();
    await accordion.locator('.source-card').first().waitFor();
    const titles = await accordion.locator('.source-card-title').allInnerTexts();
    assert.deepEqual(titles.map((t) => t.trim()), search.citations.map((c) => `${c.filename} - Page ${c.page_number}`),
      'UI citations do not match the cited documents');
    const supportIndex = search.citations.findIndex((c) => c.chunk_id === search.supporting_citation?.chunk_id);
    await accordion.locator('.source-card').nth(Math.max(supportIndex, 0)).scrollIntoViewIfNeeded();
    search.citations_screenshot = await screenshot(`${doc.company.toLowerCase()}-${doc.year}-citations`, `${doc.company} ${doc.year} citations`);
  }
  fs.writeFileSync(path.join(EVIDENCE_DIR, 'searches', `${doc.company.toLowerCase()}-${doc.year}.json`), JSON.stringify(search, null, 2));
  save();
  stepDone(stage, search.passed ? 'PASSED' : 'FAILED');
}

async function runNegativeControl(sampleDoc) {
  stage = 'negative-control';
  const control = {
    kind: 'negative_control',
    company: sampleDoc.company,
    year: sampleDoc.year,
    query: sampleDoc.fact.query,
    expected_amount: sampleDoc.fact.amount,
    passed: false,
    problems: [],
    collection_id: null,
    answer: null,
    chunk_provenance: null,
  };
  try {
    const name = `Negative control empty collection (${CLOUD_PROVIDER}-${RUN_ID})`;
    const collection = await apiPost('/api/collections', { name, is_private: true });
    control.collection_id = collection.id;
    const searchPayload = {
      question: sampleDoc.fact.query,
      collection_id: collection.id,
      user_id: results.user_id,
      config_metadata: {},
    };
    const data = await apiPost('/api/search', searchPayload);
    control.answer = String(data.answer ?? '').trim();
    control.chunk_provenance = provenance.provenanceFromResponse(data);
    control.problems = provenance.evaluateNegativeControl(control);
    control.passed = control.problems.length === 0;
  } catch (error) {
    control.problems = [error.message.slice(0, 500)];
  }
  fs.writeFileSync(path.join(EVIDENCE_DIR, 'searches', 'negative-control.json'), JSON.stringify(control, null, 2));
  stepDone(stage, control.passed ? 'PASSED' : 'FAILED');
  return control;
}

async function runAblation(primarySearch) {
  stage = 'ablation-control';
  const control = {
    kind: 'ablation',
    company: primarySearch.company,
    year: primarySearch.year,
    query: primarySearch.query,
    expected_amount: primarySearch.expected_amount,
    collection_id: primarySearch.collection_id,
    excluded_chunk_id: primarySearch.supporting_citation?.chunk_id || null,
    passed: false,
    problems: [],
    answer: null,
    chunk_provenance: null,
    ablation_leaked: false,
  };
  if (!control.excluded_chunk_id) {
    control.problems = ['no supporting chunk_id to exclude'];
    stepDone(stage, 'FAILED');
    return control;
  }
  try {
    const data = await apiPost('/api/search', {
      question: primarySearch.query,
      collection_id: primarySearch.collection_id,
      user_id: results.user_id,
      config_metadata: { exclude_chunk_ids: [control.excluded_chunk_id] },
    });
    control.answer = String(data.answer ?? '').trim();
    control.chunk_provenance = provenance.provenanceFromResponse(data);
    control.problems = provenance.evaluateAblation(control);
    control.passed = control.problems.length === 0;
  } catch (error) {
    control.problems = [error.message.slice(0, 500)];
  }
  fs.writeFileSync(path.join(EVIDENCE_DIR, 'searches', 'ablation-ibm-2024.json'), JSON.stringify(control, null, 2));
  stepDone(stage, control.passed ? 'PASSED' : 'FAILED');
  return control;
}

async function main() {
  const browser = await chromium.launch();
  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
    page = await context.newPage();
    page.setDefaultTimeout(90000);

    const user = await api('/api/auth/userinfo');
    assert.ok(user.uuid, 'userinfo did not return a user id');
    results.user_id = user.uuid;
    await page.goto(`${APP_URL}/dashboard`, { waitUntil: 'domcontentloaded' });
    await page.getByText(user.email).first().waitFor();
    await page.waitForTimeout(2000);
    await screenshot('dashboard', 'RAG Modulo dashboard');

    for (const company of COMPANIES) {
      const docs = manifest.filter((d) => d.company === company).sort((a, b) => a.year - b.year);
      assert.deepEqual(docs.map((d) => d.year), [2024, 2025]);
      const record = await createCollection(company);
      await uploadReports(record, docs);
      await waitForIngestion(record);
      for (const doc of docs) await askQuestion(record, doc);
    }

    results.provenance_controls = {};
    const sampleDoc = manifest.find((d) => d.company === 'IBM' && d.year === 2024);
    assert.ok(sampleDoc, 'IBM 2024 manifest entry required for provenance controls');
    results.provenance_controls.negative = await runNegativeControl(sampleDoc);
    save();
    const ibm2024 = results.searches.find((s) => s.company === 'IBM' && s.year === 2024 && s.passed);
    assert.ok(ibm2024, 'IBM 2024 primary search must pass before ablation');
    results.provenance_controls.ablation = await runAblation(ibm2024);
    save();

    stage = 'collections-overview';
    assert.equal(new Set(results.collections.map((c) => c.vector_db_name)).size, 2, 'Collections share a vector store');
    await page.goto(`${APP_URL}/collections`, { waitUntil: 'domcontentloaded' });
    for (const record of results.collections) await page.getByRole('heading', { name: record.name }).waitFor();
    await screenshot('collections-overview', 'IBM and RBC collections');
    stepDone(stage);

    stage = 'search-verification';
    const failed = results.searches.filter((s) => !s.passed);
    assert.equal(results.searches.length, 4, 'Expected four searches');
    assert.equal(failed.length, 0, failed.map((s) => `${s.company} ${s.year}: ${s.problems.join('; ')}`).join(' | '));
    const controlFailures = [];
    if (!results.provenance_controls?.negative?.passed) {
      controlFailures.push(`negative: ${(results.provenance_controls.negative?.problems || []).join('; ')}`);
    }
    if (!results.provenance_controls?.ablation?.passed) {
      controlFailures.push(`ablation: ${(results.provenance_controls.ablation?.problems || []).join('; ')}`);
    }
    assert.equal(controlFailures.length, 0, controlFailures.join(' | '));
  } catch (error) {
    results.failed_stage = stage;
    results.failure_reason = `${stage}: ${error.message}`.slice(0, 2000);
    save();
    if (page) await screenshot('failure', `Failure during ${stage}`).catch(() => {});
    throw error;
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
