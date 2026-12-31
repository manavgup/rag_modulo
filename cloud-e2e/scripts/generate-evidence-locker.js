#!/usr/bin/env node
/**
 * HTML Evidence Locker Generator
 * Self-contained report with embedded screenshots, search answers/citations,
 * and teardown verification for AWS + Azure cloud E2E acceptance.
 */

const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');
const { renderLifecycleSection } = require('./lifecycle-diagram');

const RUN_ID = process.env.RUN_ID || 'unknown';
const GITHUB_SHA = process.env.GITHUB_SHA || 'unknown';
const GITHUB_REF = process.env.GITHUB_REF || 'unknown';
const AWS_STATUS = process.env.AWS_STATUS || 'unknown';
const AZURE_STATUS = process.env.AZURE_STATUS || 'unknown';
const GENERATED_AT = new Date().toISOString();

function loadJson(filePath) {
    try {
        if (fs.existsSync(filePath)) {
            return JSON.parse(fs.readFileSync(filePath, 'utf8'));
        }
    } catch (e) {
        console.error(`Failed to load ${filePath}: ${e.message}`);
    }
    return null;
}

function loadImage(filePath) {
    try {
        if (fs.existsSync(filePath)) {
            const data = fs.readFileSync(filePath);
            const ext = path.extname(filePath).toLowerCase();
            const mimeType = ext === '.png' ? 'image/png' : 'image/jpeg';
            return `data:${mimeType};base64,${data.toString('base64')}`;
        }
    } catch (e) {
        console.error(`Failed to load image ${filePath}: ${e.message}`);
    }
    return null;
}

const ARCHITECTURE_SCRIPT = path.join(__dirname, 'lifecycle_architecture_diagram.py');

function tryRenderArchitecturePng(provider, evidenceDir) {
    const beforePath = path.join(evidenceDir, 'lifecycle-before.json');
    const afterPath = path.join(evidenceDir, 'lifecycle-after.json');
    if (!fs.existsSync(beforePath) && !fs.existsSync(afterPath)) {
        return null;
    }
    const outputPath = path.join(evidenceDir, `lifecycle-architecture-${provider}.png`);
    const args = [
        ARCHITECTURE_SCRIPT,
        '--provider',
        provider,
        '--output',
        outputPath,
    ];
    if (fs.existsSync(beforePath)) args.push('--before', beforePath);
    if (fs.existsSync(afterPath)) args.push('--after', afterPath);
    try {
        execFileSync('python3', args, {
            cwd: path.join(__dirname, '../..'),
            stdio: 'pipe',
            timeout: 180000,
            encoding: 'utf8',
        });
        const embedded = loadImage(outputPath);
        if (embedded) {
            console.log(`  ${provider}: architecture diagram embedded (${(fs.statSync(outputPath).size / 1024).toFixed(1)} KB PNG)`);
        }
        return embedded;
    } catch (e) {
        const detail = e.stderr?.trim() || e.stdout?.trim() || e.message;
        console.error(`  ${provider}: architecture diagram skipped (${detail})`);
        return null;
    }
}

function findScreenshots(dir) {
    const screenshots = [];
    try {
        if (fs.existsSync(dir)) {
            for (const file of fs.readdirSync(dir).sort()) {
                if (file.match(/\.(png|jpg|jpeg)$/i)) {
                    const data = loadImage(path.join(dir, file));
                    if (data) screenshots.push({ name: file, data });
                }
            }
        }
    } catch (e) {
        console.error(`Failed to scan screenshots in ${dir}: ${e.message}`);
    }
    return screenshots;
}

function loadSearchResults(dir) {
    const results = [];
    try {
        if (fs.existsSync(dir)) {
            for (const file of fs.readdirSync(dir).sort()) {
                if (!file.endsWith('.json')) continue;
                const data = loadJson(path.join(dir, file));
                if (data) results.push({ file, data });
            }
        }
    } catch (e) {
        console.error(`Failed to load searches in ${dir}: ${e.message}`);
    }
    return results;
}

function loadLog(filePath, maxLines = 120) {
    try {
        if (fs.existsSync(filePath)) {
            const lines = fs.readFileSync(filePath, 'utf8').split('\n');
            if (lines.length > maxLines) {
                return `... (${lines.length - maxLines} lines truncated)\n` + lines.slice(-maxLines).join('\n');
            }
            return lines.join('\n');
        }
    } catch (e) {
        console.error(`Failed to load log ${filePath}: ${e.message}`);
    }
    return null;
}

function getStatusColor(status) {
    if (!status) return '#6c757d';
    const s = String(status).toLowerCase();
    if (['success', 'pass', 'passed', 'verified_clean', 'completed'].includes(s)) return '#28a745';
    if (['failure', 'fail', 'failed', 'residual_resources_found'].includes(s)) return '#dc3545';
    if (['skipped', 'not_run', 'pending_verification'].includes(s)) return '#6c757d';
    if (s.includes('partial') || s.includes('only')) return '#ffc107';
    return '#17a2b8';
}

function statusBadge(status) {
    const displayStatus = status || 'UNKNOWN';
    return `<span style="background-color: ${getStatusColor(status)}; color: white; padding: 4px 12px; border-radius: 4px; font-weight: bold; font-size: 0.9em;">${escapeHtml(String(displayStatus).toUpperCase())}</span>`;
}

function escapeHtml(text) {
    if (text === null || text === undefined) return '';
    return String(text)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
}

const mark = (ok) => (ok ? '<span class="success">✓</span>' : '<span class="failure">✗</span>');

function renderScreenshot(shot, caption) {
    if (!shot) return '';
    return `<figure class="screenshot">
        <img src="${shot.data}" alt="${escapeHtml(caption || shot.name)}" loading="lazy">
        <figcaption class="screenshot-caption">${escapeHtml(caption || shot.name)} <code>${escapeHtml(shot.name)}</code></figcaption>
    </figure>`;
}

function renderSearch(r, shots) {
    const citations = r.citations || [];
    const rows = citations.map((c, i) => {
        const supporting = r.supporting_citation && (r.supporting_citation.chunk_id ? c.chunk_id === r.supporting_citation.chunk_id : c.filename === r.supporting_citation.filename && c.page_number === r.supporting_citation.page_number);
        return `<tr class="${supporting ? 'supporting' : ''}">
            <td>${i + 1}</td>
            <td><code>${escapeHtml(c.filename || c.document_id)}</code></td>
            <td>${escapeHtml(c.page_number)}</td>
            <td>${typeof c.score === 'number' ? c.score.toFixed(3) : 'N/A'}</td>
            <td class="excerpt">${escapeHtml(c.excerpt)}</td>
        </tr>`;
    }).join('');
    return `<div class="search-card">
        <h4>${escapeHtml(r.company)} ${escapeHtml(r.year)} ${statusBadge(r.passed ? 'PASSED' : 'FAILED')}</h4>
        <p><strong>Query:</strong> ${escapeHtml(r.query)}</p>
        <p><strong>Expected:</strong> ${escapeHtml(r.metric)} <code>${escapeHtml(r.currency)} ${escapeHtml(r.expected_amount)}M</code>
           in <code>${escapeHtml(r.filename)}</code> · ${escapeHtml(r.seconds ?? '?')}s · attempts: ${escapeHtml(r.attempts ?? 1)}</p>
        ${r.problems?.length ? `<div class="alert alert-warning">${escapeHtml(r.problems.join('; '))}</div>` : ''}
        <p><strong>Answer:</strong></p>
        <pre class="answer">${escapeHtml(r.answer || '(no answer)')}</pre>
        <p><strong>Year-specific retrieval:</strong> ${citations.filter((c) => c.filename === r.filename).length} of ${citations.length} citations from <code>${escapeHtml(r.filename)}</code></p>
        <p><strong>Citations (${citations.length}):</strong>
           ${r.supporting_citation ? `supporting evidence on page ${escapeHtml(r.supporting_citation.page_number)} of <code>${escapeHtml(r.supporting_citation.filename)}</code>` : ''}</p>
        <table class="grid citations">
            <thead><tr><th>#</th><th>Document</th><th>Page</th><th>Score</th><th>Excerpt</th></tr></thead>
            <tbody>${rows}</tbody>
        </table>
        ${renderScreenshot(shots.get(r.screenshot), `${r.company} ${r.year} answer in the UI`)}
        ${renderScreenshot(shots.get(r.citations_screenshot), `${r.company} ${r.year} citations in the UI`)}
    </div>`;
}

function renderTeardown(teardown) {
    if (!teardown) return `<div class="alert alert-warning">No teardown verification recorded.</div>`;
    let html = `<table>
        <tr><th>Status</th><td>${statusBadge(teardown.status)}</td></tr>
        <tr><th>Terraform destroy</th><td>${statusBadge(teardown.destroy_outcome)}</td></tr>
        <tr><th>Checked at</th><td>${escapeHtml(teardown.checked_at || 'N/A')}</td></tr>
    </table>`;
    if (teardown.checks?.length) {
        html += `<table class="grid"><thead><tr><th>Resource</th><th>Residual resources</th></tr></thead><tbody>`;
        for (const c of teardown.checks) {
            html += `<tr><td>${escapeHtml(c.resource)}</td><td>${c.residual ? `<span class="failure">${escapeHtml(c.residual)}</span>` : '<span class="success">none</span>'}</td></tr>`;
        }
        html += `</tbody></table>`;
    }
    return html;
}

function formatSeconds(seconds) {
    const s = Math.round(Number(seconds) || 0);
    return s >= 60 ? `${Math.floor(s / 60)}m ${s % 60}s` : `${s}s`;
}

function generateProviderSection(p) {
    const { provider, evidence, acceptance, screenshots, searches, log, stackLog } = p;
    const providerUpper = provider.toUpperCase();
    let html = `<div class="card" id="${provider}"><h2>${providerUpper} E2E Results ${statusBadge(p.status)}</h2>`;
    if (!evidence && !acceptance) {
        return html + `<div class="alert alert-warning"><strong>No evidence available.</strong> The ${providerUpper} job may have been skipped or failed early.</div></div>`;
    }
    if (acceptance?.failure_reason) {
        html += `<div class="alert alert-warning"><strong>Failure:</strong> ${escapeHtml(acceptance.failure_reason)}</div>`;
    }

    html += renderLifecycleSection(provider, p.lifecycleBefore, p.lifecycleAfter, {
        architecturePng: p.architecturePng || null,
    });

    const meta = { ...(evidence?.metadata || {}), ...(acceptance?.metadata || {}) };
    const link = (url, label) => (url ? `<a href="${escapeHtml(url)}"><code>${escapeHtml(label)}</code></a>` : `<code>${escapeHtml(label || 'N/A')}</code>`);
    html += `<h3>Run Metadata</h3><table>
        <tr><th>Workflow</th><td>${escapeHtml(meta.workflow || 'N/A')} / ${escapeHtml(meta.job || 'N/A')}</td></tr>
        <tr><th>Workflow run</th><td>${link(meta.workflow_run_url, `${meta.workflow_run_id || meta.run_id || 'N/A'} (attempt ${meta.workflow_run_attempt || '?'})`)}</td></tr>
        <tr><th>Commit SHA</th><td>${link(meta.commit_url, meta.github_sha)}</td></tr>
        <tr><th>Ref</th><td><code>${escapeHtml(meta.ref || GITHUB_REF)}</code></td></tr>
        <tr><th>Started</th><td>${escapeHtml(meta.started_at || 'N/A')}</td></tr>
        <tr><th>Completed</th><td>${escapeHtml(meta.completed_at || 'N/A')}</td></tr>
    </table>`;

    if (evidence?.provisioning) {
        html += `<h3>Provisioning</h3><table><tr><th>Status</th><td>${statusBadge(evidence.provisioning.status)}</td></tr>`;
        for (const [key, value] of Object.entries(evidence.provisioning.resources || {})) {
            html += `<tr><th>${escapeHtml(key)}</th><td><code>${escapeHtml(value || 'N/A')}</code></td></tr>`;
        }
        if (evidence.cost) {
            const c = evidence.cost;
            html += `<tr><th>Estimated cost</th><td>US$${escapeHtml(c.estimated_usd)} of US$${escapeHtml(c.budget_usd)} (${escapeHtml(c.hours)} h at US$${escapeHtml(c.hourly_usd)}/h) ${mark(c.within_budget)}</td></tr>`;
        }
        html += `</table>`;
    }

    if (acceptance?.steps?.length) {
        html += `<h3>Step Timings</h3><table class="grid"><thead><tr><th>Step</th><th>Status</th><th>Finished</th><th>Duration</th></tr></thead><tbody>`;
        let previous = Date.parse(meta.started_at);
        for (const s of acceptance.steps) {
            const at = Date.parse(s.at);
            const seconds = typeof s.seconds === 'number' ? s.seconds : Math.max(0, Math.round((at - previous) / 1000));
            previous = at;
            html += `<tr><td>${escapeHtml(s.name)}</td><td>${mark(s.status === 'PASSED')} ${escapeHtml(s.status)}</td><td>${escapeHtml(s.at)}</td><td>${escapeHtml(formatSeconds(seconds))}</td></tr>`;
        }
        const total = (Date.parse(meta.completed_at) - Date.parse(meta.started_at)) / 1000;
        if (Number.isFinite(total)) html += `<tr><th colspan="3">Total</th><th>${escapeHtml(formatSeconds(total))}</th></tr>`;
        html += `</tbody></table>`;
    }

    const dep = acceptance?.deployment;
    if (dep) {
        html += `<h3>Deployment</h3><table>
            <tr><th>Status</th><td>${statusBadge(dep.status)}</td></tr>
            <tr><th>Generation model</th><td><code>${escapeHtml(dep.generation_model)}</code></td></tr>
            <tr><th>Embedding model</th><td><code>${escapeHtml(dep.embedding_model)}</code> (${escapeHtml(dep.embedding_dim)} dims)</td></tr>
            <tr><th>Model runtime</th><td>${escapeHtml(dep.model_runtime || 'N/A')} on ${escapeHtml(dep.vcpus ?? '?')} vCPUs</td></tr>
            <tr><th>Images</th><td>${(dep.image_digests || []).map((d) => `<code>${escapeHtml(d)}</code>`).join('<br>')}</td></tr>
            <tr><th>Backend health</th><td><pre class="log">${escapeHtml(JSON.stringify(dep.backend_health, null, 2))}</pre></td></tr>
        </table>`;
        html += `<table class="grid"><thead><tr><th>Service</th><th>Image</th><th>State</th><th>Health</th></tr></thead><tbody>`;
        for (const s of dep.services || []) {
            html += `<tr><td>${escapeHtml(s.service)}</td><td><code>${escapeHtml(s.image)}</code></td><td>${escapeHtml(s.state)}</td><td>${escapeHtml(s.health)}</td></tr>`;
        }
        html += `</tbody></table>`;
    }

    const dv = acceptance?.document_verification;
    if (dv) {
        html += `<h3>Document Verification ${statusBadge(dv.status)}</h3>
        <table class="grid"><thead><tr><th>Report</th><th>File</th><th>Bytes</th><th>SHA256</th><th>Verified</th></tr></thead><tbody>`;
        for (const d of dv.documents || []) {
            html += `<tr><td>${escapeHtml(d.company)} ${escapeHtml(d.year)}</td><td><a href="${escapeHtml(d.url)}">${escapeHtml(d.filename)}</a></td>
                <td>${escapeHtml(d.bytes)}</td><td><code>${escapeHtml(String(d.sha256 || '').slice(0, 16))}…</code></td><td>${mark(d.verified)}</td></tr>`;
        }
        html += `</tbody></table>`;
    }

    const collections = Array.isArray(acceptance?.collections) ? acceptance.collections : [];
    html += `<h3>Collections and Ingestion</h3>`;
    if (!collections.length) html += `<div class="alert alert-warning">No collections were created.</div>`;
    for (const c of collections) {
        html += `<div class="search-card"><h4>${escapeHtml(c.name)} ${statusBadge(c.status)}</h4>
            <p>ID <code>${escapeHtml(c.id)}</code> · vector store <code>${escapeHtml(c.vector_db_name)}</code> · ingestion ${escapeHtml(c.ingestion_seconds ?? '?')}s</p>
            <table class="grid"><thead><tr><th>Report</th><th>Document ID</th><th>Bytes</th><th>Processor</th><th>Docling chunks</th><th>Milvus vectors</th><th>UI chunks</th><th>Match</th></tr></thead><tbody>`;
        const stored = (acceptance?.storage_verification?.collections || []).find((v) => v.company === c.company);
        for (const f of c.files || []) {
            const v = (stored?.files || []).find((x) => x.document_id === f.document_id);
            const ok = v && v.docling_chunks > 0 && v.docling_chunks === v.milvus_vectors && v.milvus_vectors === f.chunk_count;
            html += `<tr><td>${escapeHtml(f.filename)}</td><td><code>${escapeHtml(f.document_id)}</code></td><td>${escapeHtml(f.bytes)}</td><td>${escapeHtml(v?.producer || 'unverified')}</td><td>${escapeHtml(v?.docling_chunks ?? 'N/A')}</td><td>${escapeHtml(v?.milvus_vectors ?? 'N/A')}</td><td>${escapeHtml(f.chunk_count)}</td><td>${mark(ok)}</td></tr>`;
        }
        html += `</tbody></table>`;
        if (stored) html += `<p>Collection total: ${escapeHtml(stored.docling_chunks)} Docling chunks, ${escapeHtml(stored.milvus_vectors)} Milvus vectors (${escapeHtml(stored.dimensions)} dims)</p>`;
        html += `</div>`;
    }

    const timingRows = Array.isArray(acceptance?.ingestion_timing_rows) ? acceptance.ingestion_timing_rows : [];
    if (timingRows.length) {
        html += `<h3>Per-file ingestion timing (${providerUpper})</h3>
            <p class="meta">Docling convert and chunking are per-file wall clock (processor setup excluded; same as
            sequential path). Embedding and vector insert seconds are <strong>allocated</strong> from batch totals by
            chunk count. <code>embedding_request_count</code> is the per-file share of batch HTTP requests;
            <code>embedding_request_count_batch_total</code> is the batch total.</p>
            <table class="grid"><thead><tr>
                <th>Cloud</th><th>Company</th><th>File</th><th>Pages</th><th>Chunks</th>
                <th>Docling convert (s)</th><th>Chunking (s)</th><th>Embedding (s)</th><th>Vector insert (s)</th><th>Total (s)</th>
                <th>Embed requests</th><th>Batch size</th>
            </tr></thead><tbody>`;
        for (const row of timingRows) {
            html += `<tr>
                <td>${escapeHtml(row.cloud ?? providerUpper)}</td>
                <td>${escapeHtml(row.company ?? '')}</td>
                <td>${escapeHtml(row.filename ?? row.document_id ?? '')}</td>
                <td>${escapeHtml(row.page_count ?? '—')}</td>
                <td>${escapeHtml(row.chunk_count ?? '—')}</td>
                <td>${escapeHtml(row.docling_convert_seconds ?? '—')}</td>
                <td>${escapeHtml(row.chunking_seconds ?? '—')}</td>
                <td>${escapeHtml(row.embedding_seconds ?? '—')}</td>
                <td>${escapeHtml(row.vector_store_insert_seconds ?? '—')}</td>
                <td>${escapeHtml(row.total_seconds ?? '—')}</td>
                <td>${escapeHtml(row.embedding_request_count ?? '—')}</td>
                <td>${escapeHtml(row.embedding_batch_size ?? '—')}</td>
            </tr>`;
        }
        html += `</tbody></table>`;
    }

    const sv = acceptance?.storage_verification;
    html += `<h3>Storage Verification ${statusBadge(sv?.status || 'not_run')}</h3>`;
    if (sv?.error) html += `<div class="alert alert-warning">${escapeHtml(sv.error)}</div>`;
    if (sv?.status === 'PASSED') html += `<p>${escapeHtml(sv.citations_verified)} citations matched their stored Milvus chunks.</p>`;

    const shots = new Map(screenshots.map((s) => [s.name, s]));
    const searchList = acceptance?.searches?.length ? acceptance.searches : searches.map((s) => s.data);
    html += `<h3>Search Answers and Citations</h3>`;
    if (!searchList.length) html += `<div class="alert alert-warning">No search evidence captured.</div>`;
    for (const r of searchList) html += renderSearch(r, shots);

    const inline = new Set(searchList.flatMap((r) => [r.screenshot, r.citations_screenshot]));
    const captions = new Map((Array.isArray(acceptance?.screenshots) ? acceptance.screenshots : []).map((s) => [s.file, s.caption]));
    const gallery = screenshots.filter((s) => !inline.has(s.name));
    html += `<h3>Screenshots (${screenshots.length} total)</h3>`;
    if (!screenshots.length) html += `<div class="alert alert-warning">No screenshots embedded.</div>`;
    for (const s of gallery) html += renderScreenshot(s, captions.get(s.name));

    html += `<h3>Teardown Verification</h3>${renderTeardown(evidence?.teardown)}`;
    html += `<h3>Logs</h3>`;
    if (log) html += `<details open><summary>Acceptance log</summary><pre class="log">${escapeHtml(log)}</pre></details>`;
    if (stackLog) html += `<details><summary>Stack log</summary><pre class="log">${escapeHtml(stackLog)}</pre></details>`;
    if (p.cloudInitLog) html += `<details><summary>Cloud-init log</summary><pre class="log">${escapeHtml(p.cloudInitLog)}</pre></details>`;
    if (!log && !stackLog) html += `<div class="alert alert-warning">No logs captured.</div>`;
    return html + `</div>`;
}

function loadProvider(provider, jobStatus, evidenceRoot = 'evidence') {
    const dir = path.join(evidenceRoot, provider);
    const evidence = loadJson(path.join(dir, 'evidence.json'));
    const acceptance = loadJson(path.join(dir, 'acceptance-results.json')) || evidence?.acceptance_details || null;
    const lifecycleBefore = loadJson(path.join(dir, 'lifecycle-before.json'));
    const lifecycleAfter = loadJson(path.join(dir, 'lifecycle-after.json'));
    const passed = jobStatus === 'success' && acceptance?.overall_status === 'PASSED' && evidence?.acceptance?.overall_status === 'PASSED' && evidence?.teardown?.status === 'verified_clean';
    return {
        provider,
        evidence,
        acceptance,
        lifecycleBefore,
        lifecycleAfter,
        screenshots: findScreenshots(path.join(dir, 'screenshots')),
        searches: loadSearchResults(path.join(dir, 'searches')),
        log: loadLog(path.join(dir, 'acceptance.log'), 1500),
        stackLog: loadLog(path.join(dir, 'logs/stack.log'), 2000),
        cloudInitLog: loadLog(path.join(dir, 'logs/cloud-init.log'), 200),
        status: passed ? 'PASSED' : (jobStatus === 'skipped' && !evidence ? 'SKIPPED' : 'FAILED'),
    };
}

function buildEvidenceLockerHtml(providers, options = {}) {
    const runId = options.runId || RUN_ID;
    const githubSha = options.githubSha || GITHUB_SHA;
    const githubRef = options.githubRef || GITHUB_REF;
    const generatedAt = options.generatedAt || GENERATED_AT;
    const manifest = options.manifest || loadJson('cloud-e2e/annual-reports.json')?.documents || [];

    const summaryRows = providers.map((p) => {
        const searches = p.acceptance?.searches || [];
        const files = (Array.isArray(p.acceptance?.collections) ? p.acceptance.collections : []).flatMap((c) => c.files || []);
        const lifecycleHref =
            p.lifecycleBefore || p.lifecycleAfter
                ? `<a href="#${p.provider}-lifecycle">architecture</a>`
                : '<span class="muted">n/a</span>';
        return `<tr>
        <td><a href="#${p.provider}"><strong>${p.provider.toUpperCase()}</strong></a></td>
        <td>${statusBadge(p.status)}</td>
        <td>${files.filter((f) => f.chunk_count > 0).length} / 4</td>
        <td>${searches.filter((s) => s.passed).length} / 4</td>
        <td>${p.screenshots.length}</td>
        <td>${lifecycleHref}</td>
        <td>${statusBadge(p.evidence?.teardown?.status || 'not_run')}</td>
    </tr>`;
    }).join('');

    return `<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>RAG Modulo Cloud E2E Evidence Locker - Run ${escapeHtml(runId)}</title>
    <style>
        * { box-sizing: border-box; }
        body { font-family: "IBM Plex Sans", "Segoe UI", sans-serif; line-height: 1.6; margin: 0; padding: 20px; background: #f4f5f7; color: #161616; }
        .container { max-width: 1200px; margin: 0 auto; }
        h1,h2,h3,h4 { color: #161616; }
        h1 { border-bottom: 3px solid #0f62fe; padding-bottom: 10px; }
        h2 { border-bottom: 1px solid #e0e0e0; padding-bottom: 8px; margin-top: 28px; }
        .header { background: linear-gradient(135deg, #001d6c 0%, #0f62fe 100%); color: white; padding: 28px; border-radius: 8px; margin-bottom: 24px; }
        .header h1 { color: white; border-bottom-color: rgba(255,255,255,0.35); }
        .meta-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; margin-top: 18px; }
        .meta-item { background: rgba(255,255,255,0.12); padding: 10px 14px; border-radius: 4px; }
        .meta-item label { font-size: 0.85em; opacity: 0.9; display: block; }
        .meta-item value { font-weight: 700; font-family: ui-monospace, monospace; }
        .card { background: white; border-radius: 8px; box-shadow: 0 1px 3px rgba(0,0,0,0.08); padding: 20px; margin-bottom: 20px; }
        .status-row { display: flex; justify-content: space-between; align-items: center; padding: 14px; background: #f8f9fa; border-radius: 4px; margin: 10px 0; }
        .status-row .provider { font-weight: 700; font-size: 1.05em; }
        .alert { padding: 14px; border-radius: 4px; margin: 14px 0; }
        .alert-warning { background: #fff3cd; border: 1px solid #ffc107; color: #856404; }
        .alert-info { background: #edf5ff; border: 1px solid #a6c8ff; color: #0043ce; }
        table { width: 100%; border-collapse: collapse; margin: 14px 0; }
        th, td { padding: 10px 12px; text-align: left; border-bottom: 1px solid #e0e0e0; vertical-align: top; }
        th { background: #f8f9fa; font-weight: 600; width: 220px; }
        code { background: #e8e8e8; padding: 2px 6px; border-radius: 3px; font-family: ui-monospace, monospace; font-size: 0.9em; }
        pre { background: #161616; color: #f4f4f4; padding: 14px; border-radius: 4px; overflow: auto; font-size: 0.85em; max-height: 420px; }
        pre.answer { white-space: pre-wrap; background: #21272a; }
        pre.log { white-space: pre-wrap; word-wrap: break-word; }
        .screenshot { margin: 14px 0; border: 1px solid #e0e0e0; border-radius: 4px; overflow: hidden; }
        .screenshot img { max-width: 100%; height: auto; display: block; }
        .screenshot-caption { padding: 10px; background: #f8f9fa; font-size: 0.9em; color: #525252; }
        .search-card { border: 1px solid #e0e0e0; border-radius: 6px; padding: 14px; margin: 12px 0; background: #fcfcfc; }
        .success { color: #198038; font-weight: 700; }
        .failure { color: #da1e28; font-weight: 700; }
        table.grid th { width: auto; }
        .citations td { font-size: 0.85em; }
        .excerpt { white-space: pre-wrap; }
        tr.supporting td { background: #defbe6; }
        .steps li { margin: 2px 0; }
        details { margin: 12px 0; }
        summary { cursor: pointer; font-weight: 600; }
        .footer { text-align: center; padding: 20px; color: #6f6f6f; font-size: 0.9em; }
        .lifecycle-diagram { margin: 12px 0 20px; }
        .lifecycle-architecture { overflow-x: auto; border: 1px solid #e0e0e0; border-radius: 8px; background: #ffffff; padding: 8px; margin: 10px 0; }
        .lifecycle-architecture img { display: block; width: 100%; max-width: 100%; height: auto; }
        .lifecycle-note { font-size: 0.95em; color: #525252; margin: 8px 0; }
        .lifecycle-fallback { margin-top: 10px; }
        .lifecycle-svg { overflow-x: auto; border: 1px solid #e0e0e0; border-radius: 8px; background: #ffffff; padding: 8px; }
        .lifecycle-svg svg { display: block; max-width: 100%; height: auto; }
        .muted { color: #6f6f6f; }
    </style>
</head>
<body>
<div class="container">
    <div class="header">
        <h1>RAG Modulo Cloud E2E Evidence Locker</h1>
        <div class="meta-grid">
            <div class="meta-item"><label>Run ID</label><value>${escapeHtml(runId)}</value></div>
            <div class="meta-item"><label>Commit SHA</label><value>${escapeHtml(githubSha.substring(0, 12))}</value></div>
            <div class="meta-item"><label>Branch</label><value>${escapeHtml(githubRef.replace('refs/heads/', ''))}</value></div>
            <div class="meta-item"><label>Generated</label><value>${escapeHtml(generatedAt)}</value></div>
        </div>
    </div>

    <div class="card">
        <h2>Summary</h2>
        <table class="grid">
            <thead><tr><th>Cloud</th><th>Result</th><th>Reports indexed</th><th>Searches passed</th><th>Screenshots</th><th>Lifecycle</th><th>Teardown</th></tr></thead>
            <tbody>${summaryRows}</tbody>
        </table>
        <div class="alert alert-info">
            A pass requires the deployed app running local Qwen3-Embedding-0.6B and Qwen3-1.7B, IBM and RBC collections
            with the FY2024 and FY2025 reports indexed by Docling, matching Milvus vector counts, a correct year-specific
            answer with source and page citations for every report, browser screenshots, and verified teardown.
        </div>
    </div>

    ${providers.map(generateProviderSection).join('\n')}

    <div class="card">
        <h2>Annual Reports Under Test</h2>
        <table class="grid">
            <thead><tr><th>Company</th><th>Year</th><th>Pages</th><th>Key Metric</th></tr></thead>
            <tbody>${manifest.map((d) => `<tr><td>${escapeHtml(d.company)}</td><td>${escapeHtml(d.year)}</td><td>${escapeHtml(d.pages)}</td><td>${escapeHtml(d.fact.metric)}: ${escapeHtml(d.fact.currency)} ${escapeHtml(d.fact.amount)}M</td></tr>`).join('')}</tbody>
        </table>
    </div>

    <div class="footer">
        <p>RAG Modulo Cloud E2E Evidence Locker</p>
        <p>Generated at ${escapeHtml(generatedAt)} | Run ID: ${escapeHtml(runId)} | Commit: ${escapeHtml(githubSha.substring(0, 12))}</p>
    </div>
</div>
</body>
</html>`;
}

function generateEvidenceLocker(options = {}) {
    const evidenceRoot = options.evidenceRoot || 'evidence';
    const outputPath = options.outputPath || path.join(evidenceRoot, 'evidence-locker.html');
    const providers = [
        loadProvider('aws', options.awsStatus || AWS_STATUS, evidenceRoot),
        loadProvider('azure', options.azureStatus || AZURE_STATUS, evidenceRoot),
    ];
    if (options.skipArchitectureRender !== true) {
        for (const p of providers) {
            p.architecturePng = tryRenderArchitecturePng(p.provider, path.join(evidenceRoot, p.provider));
        }
    }
    const html = buildEvidenceLockerHtml(providers, options);
    fs.mkdirSync(path.dirname(outputPath), { recursive: true });
    fs.writeFileSync(outputPath, html);
    return { outputPath, providers, html };
}

module.exports = {
    loadJson,
    loadProvider,
    generateProviderSection,
    buildEvidenceLockerHtml,
    generateEvidenceLocker,
    tryRenderArchitecturePng,
    renderTeardown,
    escapeHtml,
};

if (require.main === module) {
    const { outputPath, providers } = generateEvidenceLocker();
    console.log(`\nEvidence locker generated: ${outputPath}`);
    for (const p of providers) {
        const lifecycle = p.lifecycleBefore || p.lifecycleAfter ? 'yes' : 'no';
        console.log(`  ${p.provider}: ${p.status}, ${p.screenshots.length} screenshots, teardown ${p.evidence?.teardown?.status || 'missing'}, lifecycle=${lifecycle}`);
    }
    console.log(`  File size: ${(fs.statSync(outputPath).size / 1024).toFixed(1)} KB`);
}
