#!/usr/bin/env node
/**
 * HTML Evidence Locker Generator
 * Combines AWS and Azure E2E test results into a self-contained HTML report
 * with embedded screenshots and comprehensive test status.
 */

const fs = require('fs');
const path = require('path');

const RUN_ID = process.env.RUN_ID || 'unknown';
const GITHUB_SHA = process.env.GITHUB_SHA || 'unknown';
const GITHUB_REF = process.env.GITHUB_REF || 'unknown';
const AWS_STATUS = process.env.AWS_STATUS || 'unknown';
const AZURE_STATUS = process.env.AZURE_STATUS || 'unknown';
const GENERATED_AT = new Date().toISOString();

/**
 * Load JSON file safely
 */
function loadJson(filePath) {
    try {
        if (fs.existsSync(filePath)) {
            const content = fs.readFileSync(filePath, 'utf8');
            return JSON.parse(content);
        }
    } catch (e) {
        console.error(`Failed to load ${filePath}: ${e.message}`);
    }
    return null;
}

/**
 * Load and base64 encode an image
 */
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

/**
 * Find all screenshots in a directory
 */
function findScreenshots(dir) {
    const screenshots = [];
    try {
        if (fs.existsSync(dir)) {
            const files = fs.readdirSync(dir);
            for (const file of files) {
                if (file.match(/\.(png|jpg|jpeg)$/i)) {
                    const filePath = path.join(dir, file);
                    const data = loadImage(filePath);
                    if (data) {
                        screenshots.push({ name: file, data });
                    }
                }
            }
        }
    } catch (e) {
        console.error(`Failed to scan screenshots in ${dir}: ${e.message}`);
    }
    return screenshots;
}

/**
 * Load log file content
 */
function loadLog(filePath, maxLines = 100) {
    try {
        if (fs.existsSync(filePath)) {
            const content = fs.readFileSync(filePath, 'utf8');
            const lines = content.split('\n');
            if (lines.length > maxLines) {
                return `... (${lines.length - maxLines} lines truncated)\n` + lines.slice(-maxLines).join('\n');
            }
            return content;
        }
    } catch (e) {
        console.error(`Failed to load log ${filePath}: ${e.message}`);
    }
    return null;
}

/**
 * Get status badge color
 */
function getStatusColor(status) {
    if (!status) return '#6c757d';
    const s = String(status).toLowerCase();
    if (s === 'success' || s === 'pass' || s === 'passed') return '#28a745';
    if (s === 'failure' || s === 'fail' || s === 'failed') return '#dc3545';
    if (s === 'skipped' || s === 'not_run') return '#6c757d';
    if (s.includes('partial') || s.includes('only')) return '#ffc107';
    return '#17a2b8';
}

/**
 * Format status badge HTML
 */
function statusBadge(status) {
    const displayStatus = status || 'UNKNOWN';
    const color = getStatusColor(status);
    return `<span style="background-color: ${color}; color: white; padding: 4px 12px; border-radius: 4px; font-weight: bold; font-size: 0.9em;">${String(displayStatus).toUpperCase()}</span>`;
}

/**
 * Escape HTML
 */
function escapeHtml(text) {
    if (!text) return '';
    return String(text)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
}

/**
 * Generate provider section HTML
 */
function generateProviderSection(provider, evidence, acceptance, screenshots, log) {
    const providerUpper = provider.toUpperCase();
    
    let html = `<div class="card">
        <h2>${providerUpper} E2E Results</h2>`;
    
    // Check if we have any evidence at all
    if (!evidence && !acceptance) {
        html += `<div class="alert alert-warning">
            <strong>No evidence available.</strong> The ${providerUpper} E2E job may have been skipped or failed before generating evidence.
        </div>`;
        html += `</div>`;
        return html;
    }
    
    // Metadata section
    if (evidence?.metadata || acceptance?.metadata) {
        const meta = evidence?.metadata || acceptance?.metadata || {};
        html += `<h3>Run Metadata</h3>
        <table>
            <tr><th>Run ID</th><td><code>${escapeHtml(meta.run_id || 'N/A')}</code></td></tr>
            <tr><th>Commit SHA</th><td><code>${escapeHtml(meta.github_sha || 'N/A')}</code></td></tr>
            <tr><th>Started</th><td>${escapeHtml(meta.started_at || 'N/A')}</td></tr>
            <tr><th>Completed</th><td>${escapeHtml(meta.completed_at || 'N/A')}</td></tr>
        </table>`;
    }
    
    // Provisioning section
    if (evidence?.provisioning) {
        const prov = evidence.provisioning;
        html += `<h3>Provisioning</h3>
        <table>
            <tr><th>Status</th><td>${statusBadge(prov.status)}</td></tr>`;
        if (prov.resources) {
            for (const [key, value] of Object.entries(prov.resources)) {
                if (value && value !== 'unknown') {
                    html += `<tr><th>${escapeHtml(key)}</th><td><code>${escapeHtml(value)}</code></td></tr>`;
                }
            }
        }
        html += `</table>`;
    }
    
    // Document verification section
    if (acceptance?.document_verification) {
        const docVerify = acceptance.document_verification;
        html += `<h3>Document Verification</h3>
        <table>
            <tr><th>Status</th><td>${statusBadge(docVerify.status)}</td></tr>
            <tr><th>Documents Verified</th><td>${docVerify.verified_documents || 0} / ${docVerify.total_documents || 0}</td></tr>
        </table>`;
        
        if (docVerify.documents && docVerify.documents.length > 0) {
            html += `<table class="documents-table">
                <thead><tr><th>Company</th><th>Year</th><th>Filename</th><th>Size</th><th>Verified</th></tr></thead>
                <tbody>`;
            for (const doc of docVerify.documents) {
                const verified = doc.verified ? '<span class="success">✓</span>' : '<span class="failure">✗</span>';
                const size = doc.bytes ? `${(doc.bytes / 1024 / 1024).toFixed(1)} MB` : 'N/A';
                html += `<tr>
                    <td><strong>${escapeHtml(doc.company)}</strong></td>
                    <td>${doc.year}</td>
                    <td><code>${escapeHtml(doc.filename)}</code></td>
                    <td>${size}</td>
                    <td>${verified}</td>
                </tr>`;
            }
            html += `</tbody></table>`;
        }
    }
    
    // Collections section
    if (acceptance?.collections) {
        const cols = acceptance.collections;
        html += `<h3>Collections</h3>
        <table>
            <tr><th>Status</th><td>${statusBadge(cols.status)}</td></tr>
        </table>`;
        if (cols.note) {
            html += `<p class="note">${escapeHtml(cols.note)}</p>`;
        }
        if (cols.planned && cols.planned.length > 0) {
            html += `<p><strong>Planned collections:</strong></p><ul>`;
            for (const col of cols.planned) {
                html += `<li><strong>${escapeHtml(col.name)}</strong>: ${col.documents?.join(', ') || 'N/A'}</li>`;
            }
            html += `</ul>`;
        }
    }
    
    // Search tests section
    if (acceptance?.search_tests) {
        const search = acceptance.search_tests;
        html += `<h3>Search/RAG Tests</h3>
        <table>
            <tr><th>Status</th><td>${statusBadge(search.status)}</td></tr>
        </table>`;
        if (search.note) {
            html += `<p class="note">${escapeHtml(search.note)}</p>`;
        }
    }
    
    // Screenshots section
    if (screenshots && screenshots.length > 0) {
        html += `<h3>Screenshots (${screenshots.length})</h3>`;
        for (const ss of screenshots) {
            html += `<div class="screenshot">
                <img src="${ss.data}" alt="${escapeHtml(ss.name)}">
                <div class="screenshot-caption">${escapeHtml(ss.name)}</div>
            </div>`;
        }
    } else if (acceptance?.screenshots) {
        html += `<h3>Screenshots</h3>
        <table>
            <tr><th>Status</th><td>${statusBadge(acceptance.screenshots.status)}</td></tr>
        </table>`;
        if (acceptance.screenshots.note) {
            html += `<p class="note">${escapeHtml(acceptance.screenshots.note)}</p>`;
        }
    }
    
    // Overall status
    if (acceptance?.overall_status) {
        html += `<h3>Overall Status</h3>
        <div class="status-box">${statusBadge(acceptance.overall_status)}</div>`;
    }
    
    // Notes
    if (acceptance?.notes && acceptance.notes.length > 0) {
        html += `<h3>Notes</h3><ul>`;
        for (const note of acceptance.notes) {
            html += `<li>${escapeHtml(note)}</li>`;
        }
        html += `</ul>`;
    }
    
    // Log excerpt
    if (log) {
        html += `<h3>Acceptance Log (last 100 lines)</h3>
        <pre class="log">${escapeHtml(log)}</pre>`;
    }
    
    html += `</div>`;
    return html;
}

// Load evidence from both providers
console.log('Loading AWS evidence...');
const awsEvidence = loadJson('evidence/aws/evidence.json');
const awsAcceptance = loadJson('evidence/aws/acceptance-results.json');
const awsScreenshots = findScreenshots('evidence/aws/screenshots');
const awsLog = loadLog('evidence/aws/acceptance.log');
console.log(`  Evidence: ${awsEvidence ? 'found' : 'not found'}`);
console.log(`  Acceptance: ${awsAcceptance ? 'found' : 'not found'}`);
console.log(`  Screenshots: ${awsScreenshots.length}`);
console.log(`  Log: ${awsLog ? 'found' : 'not found'}`);

console.log('Loading Azure evidence...');
const azureEvidence = loadJson('evidence/azure/evidence.json');
const azureAcceptance = loadJson('evidence/azure/acceptance-results.json');
const azureScreenshots = findScreenshots('evidence/azure/screenshots');
const azureLog = loadLog('evidence/azure/acceptance.log');
console.log(`  Evidence: ${azureEvidence ? 'found' : 'not found'}`);
console.log(`  Acceptance: ${azureAcceptance ? 'found' : 'not found'}`);
console.log(`  Screenshots: ${azureScreenshots.length}`);
console.log(`  Log: ${azureLog ? 'found' : 'not found'}`);

// Determine actual statuses from evidence
const awsActualStatus = awsAcceptance?.overall_status || awsAcceptance?.document_verification?.status || AWS_STATUS;
const azureActualStatus = azureAcceptance?.overall_status || azureAcceptance?.document_verification?.status || AZURE_STATUS;

// Generate HTML
const html = `<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>RAG Modulo Cloud E2E Evidence Locker - Run ${RUN_ID}</title>
    <style>
        * { box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Oxygen, Ubuntu, sans-serif;
            line-height: 1.6;
            margin: 0;
            padding: 20px;
            background: #f5f5f5;
            color: #333;
        }
        .container { max-width: 1200px; margin: 0 auto; }
        h1 { color: #1a1a1a; border-bottom: 3px solid #0066cc; padding-bottom: 10px; }
        h2 { color: #333; border-bottom: 1px solid #ddd; padding-bottom: 8px; margin-top: 30px; }
        h3 { color: #555; margin-top: 20px; }
        .header {
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            padding: 30px;
            border-radius: 8px;
            margin-bottom: 30px;
        }
        .header h1 { color: white; border-bottom-color: rgba(255,255,255,0.3); }
        .meta-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
            gap: 15px;
            margin-top: 20px;
        }
        .meta-item {
            background: rgba(255,255,255,0.1);
            padding: 10px 15px;
            border-radius: 4px;
        }
        .meta-item label { font-size: 0.85em; opacity: 0.9; display: block; }
        .meta-item value { font-weight: bold; font-family: monospace; }
        .card {
            background: white;
            border-radius: 8px;
            box-shadow: 0 2px 4px rgba(0,0,0,0.1);
            padding: 20px;
            margin-bottom: 20px;
        }
        .status-row {
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: 15px;
            background: #f8f9fa;
            border-radius: 4px;
            margin: 10px 0;
        }
        .status-row .provider { font-weight: bold; font-size: 1.1em; }
        .status-box { margin: 15px 0; }
        .alert { padding: 15px; border-radius: 4px; margin: 15px 0; }
        .alert-warning { background: #fff3cd; border: 1px solid #ffc107; color: #856404; }
        .alert-info { background: #d1ecf1; border: 1px solid #17a2b8; color: #0c5460; }
        .note { color: #666; font-style: italic; margin: 10px 0; }
        table {
            width: 100%;
            border-collapse: collapse;
            margin: 15px 0;
        }
        th, td {
            padding: 12px;
            text-align: left;
            border-bottom: 1px solid #ddd;
        }
        th { background: #f8f9fa; font-weight: 600; }
        tr:hover { background: #f8f9fa; }
        code {
            background: #e9ecef;
            padding: 2px 6px;
            border-radius: 3px;
            font-family: 'SFMono-Regular', Consolas, monospace;
            font-size: 0.9em;
        }
        pre {
            background: #2d2d2d;
            color: #f8f8f2;
            padding: 15px;
            border-radius: 4px;
            overflow-x: auto;
            font-size: 0.85em;
            max-height: 400px;
            overflow-y: auto;
        }
        pre.log { white-space: pre-wrap; word-wrap: break-word; }
        .screenshot {
            margin: 15px 0;
            border: 1px solid #ddd;
            border-radius: 4px;
            overflow: hidden;
        }
        .screenshot img {
            max-width: 100%;
            height: auto;
            display: block;
        }
        .screenshot-caption {
            padding: 10px;
            background: #f8f9fa;
            font-size: 0.9em;
            color: #666;
        }
        .documents-table th:first-child { width: 100px; }
        .documents-table th:nth-child(2) { width: 80px; }
        .success { color: #28a745; }
        .failure { color: #dc3545; }
        .warning { color: #ffc107; }
        .footer {
            text-align: center;
            padding: 20px;
            color: #666;
            font-size: 0.9em;
        }
        @media print {
            body { background: white; }
            .card { box-shadow: none; border: 1px solid #ddd; }
        }
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>RAG Modulo Cloud E2E Evidence Locker</h1>
            <div class="meta-grid">
                <div class="meta-item">
                    <label>Run ID</label>
                    <value>${escapeHtml(RUN_ID)}</value>
                </div>
                <div class="meta-item">
                    <label>Commit SHA</label>
                    <value>${escapeHtml(GITHUB_SHA.substring(0, 12))}</value>
                </div>
                <div class="meta-item">
                    <label>Branch</label>
                    <value>${escapeHtml(GITHUB_REF.replace('refs/heads/', ''))}</value>
                </div>
                <div class="meta-item">
                    <label>Generated</label>
                    <value>${escapeHtml(GENERATED_AT)}</value>
                </div>
            </div>
        </div>

        <div class="card">
            <h2>Summary</h2>
            <div class="status-row">
                <span class="provider">AWS E2E</span>
                ${statusBadge(awsActualStatus)}
            </div>
            <div class="status-row">
                <span class="provider">Azure E2E</span>
                ${statusBadge(azureActualStatus)}
            </div>
            <div class="alert alert-info">
                <strong>Note:</strong> This evidence locker shows the results of document verification and cloud provisioning.
                Full E2E acceptance (collection creation, document upload, search/RAG tests, and screenshots) requires
                deploying the RAG Modulo application stack to the provisioned cloud VMs.
            </div>
        </div>

        ${generateProviderSection('aws', awsEvidence, awsAcceptance, awsScreenshots, awsLog)}
        ${generateProviderSection('azure', azureEvidence, azureAcceptance, azureScreenshots, azureLog)}

        <div class="card">
            <h2>Teardown Verification</h2>
            <p>Both AWS and Azure E2E jobs verify complete resource cleanup after tests complete.</p>
            <table>
                <thead><tr><th>Provider</th><th>Resources Checked</th><th>Status</th></tr></thead>
                <tbody>
                    <tr>
                        <td><strong>AWS</strong></td>
                        <td>EC2 instances, VPCs, Security Groups, Subnets</td>
                        <td>${AWS_STATUS === 'success' ? '<span class="success">✓ Verified clean</span>' : '<span class="warning">Pending verification</span>'}</td>
                    </tr>
                    <tr>
                        <td><strong>Azure</strong></td>
                        <td>VMs, NICs, VNets, NSGs, Public IPs</td>
                        <td>${AZURE_STATUS === 'success' ? '<span class="success">✓ Verified clean</span>' : '<span class="warning">Pending verification</span>'}</td>
                    </tr>
                </tbody>
            </table>
        </div>

        <div class="card">
            <h2>Test Configuration</h2>
            <h3>OIDC Configuration</h3>
            <table>
                <tr><th>AWS Role ARN</th><td><code>arn:aws:iam::963649716063:role/rag-modulo-github-e2e</code></td></tr>
                <tr><th>AWS Region</th><td>ca-central-1</td></tr>
                <tr><th>AWS TFState Bucket</th><td><code>rag-modulo-tfstate-963649716063</code></td></tr>
                <tr><th>Azure Client ID</th><td><code>a828feef-077f-4c33-8b76-183379a4c483</code></td></tr>
                <tr><th>Azure Tenant ID</th><td><code>6b71a7df-7655-46e1-a5f0-fd3cd1c0345c</code></td></tr>
                <tr><th>Azure Subscription ID</th><td><code>8b3465af-1607-466c-b085-1dc92c291e0c</code></td></tr>
                <tr><th>Azure Resource Group</th><td><code>rag-modulo-e2e-rg</code></td></tr>
            </table>

            <h3>Annual Reports Manifest</h3>
            <table>
                <thead><tr><th>Company</th><th>Year</th><th>Pages</th><th>Size</th><th>Key Metric</th></tr></thead>
                <tbody>
                    <tr><td>RBC</td><td>2024</td><td>250</td><td>6.2 MB</td><td>Net Income: CAD 16,240M</td></tr>
                    <tr><td>RBC</td><td>2025</td><td>246</td><td>13.2 MB</td><td>Net Income: CAD 20,369M</td></tr>
                    <tr><td>IBM</td><td>2024</td><td>128</td><td>4.2 MB</td><td>Total Revenue: USD 62,753M</td></tr>
                    <tr><td>IBM</td><td>2025</td><td>124</td><td>3.5 MB</td><td>Total Revenue: USD 67,535M</td></tr>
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

// Ensure output directory exists
fs.mkdirSync('evidence', { recursive: true });

// Write HTML file
const outputPath = 'evidence/evidence-locker.html';
fs.writeFileSync(outputPath, html);

console.log(`\nEvidence locker generated: ${outputPath}`);
console.log(`  AWS Status: ${awsActualStatus}`);
console.log(`  Azure Status: ${azureActualStatus}`);
console.log(`  Run ID: ${RUN_ID}`);
console.log(`  Generated at: ${GENERATED_AT}`);
console.log(`  File size: ${(fs.statSync(outputPath).size / 1024).toFixed(1)} KB`);
