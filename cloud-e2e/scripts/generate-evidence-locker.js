#!/usr/bin/env node
/**
 * HTML Evidence Locker Generator
 * Self-contained report with embedded screenshots, search answers/citations,
 * and teardown verification for AWS + Azure cloud E2E acceptance.
 */

const fs = require('fs');
const path = require('path');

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
    return `<span style="background-color: ${getStatusColor(status)}; color: white; padding: 4px 12px; border-radius: 4px; font-weight: bold; font-size: 0.9em;">${String(displayStatus).toUpperCase()}</span>`;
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

function renderSearchBlock(acceptance, searchFiles) {
    let html = `<h3>Search / RAG Results</h3>`;
    const summary = acceptance?.search_tests;
    if (summary) {
        html += `<table>
            <tr><th>Status</th><td>${statusBadge(summary.status)}</td></tr>
            <tr><th>Completed</th><td>${summary.completed ?? 0}</td></tr>
        </table>`;
        if (Array.isArray(summary.results) && summary.results.length) {
            html += `<div class="search-results">`;
            for (const r of summary.results) {
                html += `<div class="search-card">
                    <h4>${escapeHtml(r.company)} ${escapeHtml(r.year)} ${r.passed ? '<span class="success">✓</span>' : '<span class="failure">✗</span>'}</h4>
                    <p><strong>Query:</strong> ${escapeHtml(r.query)}</p>
                    <p><strong>Expected amount:</strong> <code>${escapeHtml(r.expected_amount)}</code></p>
                    <p><strong>Answer:</strong></p>
                    <pre class="answer">${escapeHtml(r.answer)}</pre>
                    <p><strong>Documents cited:</strong> ${escapeHtml(r.documents)}</p>
                </div>`;
            }
            html += `</div>`;
        }
    }

    if (searchFiles.length) {
        html += `<h4>Raw search payloads</h4>`;
        for (const s of searchFiles) {
            const answer = s.data?.answer || '';
            const docs = s.data?.documents || [];
            const chunks = s.data?.query_results || [];
            html += `<div class="search-card">
                <h4>${escapeHtml(s.file)}</h4>
                <p><strong>Answer:</strong></p>
                <pre class="answer">${escapeHtml(answer)}</pre>
                <p><strong>Documents (${docs.length}):</strong></p>
                <pre class="log">${escapeHtml(JSON.stringify(docs, null, 2).slice(0, 4000))}</pre>
                <p><strong>Query results / citations (${chunks.length}):</strong></p>
                <pre class="log">${escapeHtml(JSON.stringify(chunks, null, 2).slice(0, 4000))}</pre>
            </div>`;
        }
    } else if (!summary) {
        html += `<div class="alert alert-warning">No search evidence captured.</div>`;
    }
    return html;
}

function generateProviderSection(provider, evidence, acceptance, screenshots, searchFiles, log) {
    const providerUpper = provider.toUpperCase();
    let html = `<div class="card"><h2>${providerUpper} E2E Results</h2>`;

    if (!evidence && !acceptance) {
        html += `<div class="alert alert-warning"><strong>No evidence available.</strong> The ${providerUpper} job may have been skipped or failed early.</div></div>`;
        return html;
    }

    const meta = acceptance?.metadata || evidence?.metadata || {};
    html += `<h3>Run Metadata</h3>
    <table>
        <tr><th>Run ID</th><td><code>${escapeHtml(meta.run_id || 'N/A')}</code></td></tr>
        <tr><th>Commit SHA</th><td><code>${escapeHtml(meta.github_sha || 'N/A')}</code></td></tr>
        <tr><th>VM IP</th><td><code>${escapeHtml(meta.vm_ip || evidence?.provisioning?.resources?.public_ip || 'N/A')}</code></td></tr>
        <tr><th>Started</th><td>${escapeHtml(meta.started_at || 'N/A')}</td></tr>
        <tr><th>Completed</th><td>${escapeHtml(meta.completed_at || 'N/A')}</td></tr>
    </table>`;

    if (evidence?.provisioning) {
        const prov = evidence.provisioning;
        html += `<h3>Provisioning</h3><table><tr><th>Status</th><td>${statusBadge(prov.status)}</td></tr>`;
        if (prov.resources) {
            for (const [key, value] of Object.entries(prov.resources)) {
                if (value && value !== 'unknown') {
                    html += `<tr><th>${escapeHtml(key)}</th><td><code>${escapeHtml(value)}</code></td></tr>`;
                }
            }
        }
        html += `</table>`;
    }

    if (acceptance?.document_verification) {
        const docVerify = acceptance.document_verification;
        html += `<h3>Document Verification</h3>
        <table>
            <tr><th>Status</th><td>${statusBadge(docVerify.status)}</td></tr>
            <tr><th>Documents Verified</th><td>${docVerify.verified_documents || 0} / ${docVerify.total_documents || 0}</td></tr>
        </table>`;
        if (docVerify.documents?.length) {
            html += `<table class="documents-table"><thead><tr><th>Company</th><th>Year</th><th>Filename</th><th>Verified</th></tr></thead><tbody>`;
            for (const doc of docVerify.documents) {
                html += `<tr>
                    <td><strong>${escapeHtml(doc.company)}</strong></td>
                    <td>${escapeHtml(doc.year)}</td>
                    <td><code>${escapeHtml(doc.filename)}</code></td>
                    <td>${doc.verified ? '<span class="success">✓</span>' : '<span class="failure">✗</span>'}</td>
                </tr>`;
            }
            html += `</tbody></table>`;
        }
    }

    if (acceptance?.collections) {
        const cols = acceptance.collections;
        html += `<h3>Collections</h3>
        <table>
            <tr><th>Status</th><td>${statusBadge(cols.status)}</td></tr>
            <tr><th>Created</th><td>${cols.created ?? 'N/A'}</td></tr>
            <tr><th>IBM collection</th><td><code>${escapeHtml(cols.ibm_collection_id || 'N/A')}</code></td></tr>
            <tr><th>RBC collection</th><td><code>${escapeHtml(cols.rbc_collection_id || 'N/A')}</code></td></tr>
        </table>`;
    }

    if (acceptance?.documents) {
        html += `<h3>Document Uploads</h3>
        <table>
            <tr><th>Status</th><td>${statusBadge(acceptance.documents.status)}</td></tr>
            <tr><th>Uploaded</th><td>${acceptance.documents.uploaded ?? 0} / 4</td></tr>
        </table>`;
    }

    html += renderSearchBlock(acceptance, searchFiles);

    if (screenshots.length) {
        html += `<h3>Screenshots (${screenshots.length})</h3>`;
        for (const ss of screenshots) {
            html += `<div class="screenshot">
                <img src="${ss.data}" alt="${escapeHtml(ss.name)}">
                <div class="screenshot-caption">${escapeHtml(ss.name)}</div>
            </div>`;
        }
    } else {
        html += `<h3>Screenshots</h3><div class="alert alert-warning">No screenshots embedded.</div>`;
    }

    if (evidence?.teardown) {
        html += `<h3>Teardown</h3>
        <table><tr><th>Status</th><td>${statusBadge(evidence.teardown.status)}</td></tr></table>`;
    }

    if (acceptance?.overall_status) {
        html += `<h3>Overall Status</h3><div class="status-box">${statusBadge(acceptance.overall_status)}</div>`;
        if (acceptance.failure_reason) {
            html += `<div class="alert alert-warning"><strong>Failure reason:</strong> ${escapeHtml(acceptance.failure_reason)}</div>`;
        }
    }

    if (acceptance?.notes?.length) {
        html += `<h3>Notes</h3><ul>`;
        for (const note of acceptance.notes) html += `<li>${escapeHtml(note)}</li>`;
        html += `</ul>`;
    }

    if (log) {
        html += `<h3>Acceptance Log (last 120 lines)</h3><pre class="log">${escapeHtml(log)}</pre>`;
    }

    html += `</div>`;
    return html;
}

console.log('Loading AWS evidence...');
const awsEvidence = loadJson('evidence/aws/evidence.json');
const awsAcceptance = loadJson('evidence/aws/acceptance-results.json') || loadJson('evidence/aws/acceptance-result.json');
const awsScreenshots = findScreenshots('evidence/aws/screenshots');
const awsSearches = loadSearchResults('evidence/aws/searches');
const awsLog = loadLog('evidence/aws/acceptance.log');
console.log(`  Evidence: ${awsEvidence ? 'found' : 'missing'}; Acceptance: ${awsAcceptance ? 'found' : 'missing'}; Screenshots: ${awsScreenshots.length}; Searches: ${awsSearches.length}`);

console.log('Loading Azure evidence...');
const azureEvidence = loadJson('evidence/azure/evidence.json');
const azureAcceptance = loadJson('evidence/azure/acceptance-results.json') || loadJson('evidence/azure/acceptance-result.json');
const azureScreenshots = findScreenshots('evidence/azure/screenshots');
const azureSearches = loadSearchResults('evidence/azure/searches');
const azureLog = loadLog('evidence/azure/acceptance.log');
console.log(`  Evidence: ${azureEvidence ? 'found' : 'missing'}; Acceptance: ${azureAcceptance ? 'found' : 'missing'}; Screenshots: ${azureScreenshots.length}; Searches: ${azureSearches.length}`);

const awsActualStatus = awsAcceptance?.overall_status || awsEvidence?.acceptance?.overall_status || AWS_STATUS;
const azureActualStatus = azureAcceptance?.overall_status || azureEvidence?.acceptance?.overall_status || AZURE_STATUS;
const awsTeardown = awsEvidence?.teardown?.status || 'pending_verification';
const azureTeardown = azureEvidence?.teardown?.status || 'pending_verification';

const html = `<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>RAG Modulo Cloud E2E Evidence Locker - Run ${escapeHtml(RUN_ID)}</title>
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
        .footer { text-align: center; padding: 20px; color: #6f6f6f; font-size: 0.9em; }
    </style>
</head>
<body>
<div class="container">
    <div class="header">
        <h1>RAG Modulo Cloud E2E Evidence Locker</h1>
        <div class="meta-grid">
            <div class="meta-item"><label>Run ID</label><value>${escapeHtml(RUN_ID)}</value></div>
            <div class="meta-item"><label>Commit SHA</label><value>${escapeHtml(GITHUB_SHA.substring(0, 12))}</value></div>
            <div class="meta-item"><label>Branch</label><value>${escapeHtml(GITHUB_REF.replace('refs/heads/', ''))}</value></div>
            <div class="meta-item"><label>Generated</label><value>${escapeHtml(GENERATED_AT)}</value></div>
        </div>
    </div>

    <div class="card">
        <h2>Summary</h2>
        <div class="status-row"><span class="provider">AWS E2E</span>${statusBadge(awsActualStatus)}</div>
        <div class="status-row"><span class="provider">Azure E2E</span>${statusBadge(azureActualStatus)}</div>
        <div class="alert alert-info">
            Full acceptance requires deployed app, IBM + RBC collections, 2024/2025 PDF uploads,
            indexed search answers with citations, screenshots, and verified teardown on both clouds.
            <strong>DOCUMENT_VERIFICATION_ONLY is not a pass.</strong>
        </div>
    </div>

    ${generateProviderSection('aws', awsEvidence, awsAcceptance, awsScreenshots, awsSearches, awsLog)}
    ${generateProviderSection('azure', azureEvidence, azureAcceptance, azureScreenshots, azureSearches, azureLog)}

    <div class="card">
        <h2>Teardown Verification</h2>
        <table>
            <thead><tr><th>Provider</th><th>Resources Checked</th><th>Status</th></tr></thead>
            <tbody>
                <tr>
                    <td><strong>AWS</strong></td>
                    <td>EC2 instances, VPCs (RunId-tagged)</td>
                    <td>${statusBadge(awsTeardown)}</td>
                </tr>
                <tr>
                    <td><strong>Azure</strong></td>
                    <td>VMs, NICs, VNets (RunId-tagged)</td>
                    <td>${statusBadge(azureTeardown)}</td>
                </tr>
            </tbody>
        </table>
    </div>

    <div class="card">
        <h2>Annual Reports Under Test</h2>
        <table>
            <thead><tr><th>Company</th><th>Year</th><th>Pages</th><th>Key Metric</th></tr></thead>
            <tbody>
                <tr><td>RBC</td><td>2024</td><td>250</td><td>Net Income CAD 16,240M</td></tr>
                <tr><td>RBC</td><td>2025</td><td>246</td><td>Net Income CAD 20,369M</td></tr>
                <tr><td>IBM</td><td>2024</td><td>128</td><td>Total Revenue USD 62,753M</td></tr>
                <tr><td>IBM</td><td>2025</td><td>124</td><td>Total Revenue USD 67,535M</td></tr>
            </tbody>
        </table>
    </div>

    <div class="footer">
        <p>RAG Modulo Cloud E2E Evidence Locker</p>
        <p>Generated at ${escapeHtml(GENERATED_AT)} | Run ID: ${escapeHtml(RUN_ID)} | Commit: ${escapeHtml(GITHUB_SHA.substring(0, 12))}</p>
    </div>
</div>
</body>
</html>`;

fs.mkdirSync('evidence', { recursive: true });
const outputPath = 'evidence/evidence-locker.html';
fs.writeFileSync(outputPath, html);
console.log(`\nEvidence locker generated: ${outputPath}`);
console.log(`  AWS Status: ${awsActualStatus} (teardown: ${awsTeardown})`);
console.log(`  Azure Status: ${azureActualStatus} (teardown: ${azureTeardown})`);
console.log(`  File size: ${(fs.statSync(outputPath).size / 1024).toFixed(1)} KB`);
