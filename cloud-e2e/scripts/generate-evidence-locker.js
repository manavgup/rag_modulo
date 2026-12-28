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
            return JSON.parse(fs.readFileSync(filePath, 'utf8'));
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
 * Get status badge color
 */
function getStatusColor(status) {
    switch (status?.toLowerCase()) {
        case 'success': return '#28a745';
        case 'failure': return '#dc3545';
        case 'skipped': return '#6c757d';
        default: return '#ffc107';
    }
}

/**
 * Format status badge HTML
 */
function statusBadge(status) {
    const color = getStatusColor(status);
    return `<span style="background-color: ${color}; color: white; padding: 4px 12px; border-radius: 4px; font-weight: bold;">${status?.toUpperCase() || 'UNKNOWN'}</span>`;
}

// Load evidence from both providers
const awsEvidence = loadJson('evidence/aws/evidence.json');
const awsAcceptance = loadJson('evidence/aws/acceptance-results.json');
const awsScreenshots = findScreenshots('evidence/aws/screenshots');

const azureEvidence = loadJson('evidence/azure/evidence.json');
const azureAcceptance = loadJson('evidence/azure/acceptance-results.json');
const azureScreenshots = findScreenshots('evidence/azure/screenshots');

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
        }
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
                    <value>${RUN_ID}</value>
                </div>
                <div class="meta-item">
                    <label>Commit SHA</label>
                    <value>${GITHUB_SHA.substring(0, 12)}</value>
                </div>
                <div class="meta-item">
                    <label>Branch</label>
                    <value>${GITHUB_REF.replace('refs/heads/', '')}</value>
                </div>
                <div class="meta-item">
                    <label>Generated</label>
                    <value>${GENERATED_AT}</value>
                </div>
            </div>
        </div>

        <div class="card">
            <h2>Summary</h2>
            <div class="status-row">
                <span class="provider">AWS E2E</span>
                ${statusBadge(AWS_STATUS)}
            </div>
            <div class="status-row">
                <span class="provider">Azure E2E</span>
                ${statusBadge(AZURE_STATUS)}
            </div>
        </div>

        <div class="card">
            <h2>AWS E2E Results</h2>
            ${awsEvidence ? `
            <h3>Provisioning</h3>
            <table>
                <tr><th>Instance ID</th><td><code>${awsEvidence.provisioning?.resources?.instance_id || 'N/A'}</code></td></tr>
                <tr><th>Public IP</th><td><code>${awsEvidence.provisioning?.resources?.public_ip || 'N/A'}</code></td></tr>
                <tr><th>Region</th><td>${awsEvidence.provisioning?.resources?.region || 'ca-central-1'}</td></tr>
                <tr><th>Provisioning Status</th><td>${statusBadge(awsEvidence.provisioning?.status)}</td></tr>
            </table>
            ` : '<p>No AWS provisioning evidence available.</p>'}
            
            ${awsAcceptance ? `
            <h3>Document Verification</h3>
            <table class="documents-table">
                <thead>
                    <tr><th>Company</th><th>Year</th><th>Verified</th><th>SHA256</th></tr>
                </thead>
                <tbody>
                    ${(awsAcceptance.documents || []).map(doc => `
                    <tr>
                        <td><strong>${doc.company}</strong></td>
                        <td>${doc.year}</td>
                        <td>${doc.verified ? '<span class="success">✓</span>' : '<span class="failure">✗</span>'}</td>
                        <td><code>${doc.sha256?.substring(0, 16)}...</code></td>
                    </tr>
                    `).join('')}
                </tbody>
            </table>
            
            <h3>Collections</h3>
            <table>
                <thead><tr><th>Collection</th><th>Documents</th><th>Status</th></tr></thead>
                <tbody>
                    ${Object.entries(awsAcceptance.collections || {}).map(([key, col]) => `
                    <tr>
                        <td><strong>${col.name}</strong></td>
                        <td>${col.documents_uploaded}</td>
                        <td>${col.status}</td>
                    </tr>
                    `).join('')}
                </tbody>
            </table>
            ` : '<p>No AWS acceptance results available.</p>'}
            
            ${awsScreenshots.length > 0 ? `
            <h3>Screenshots</h3>
            ${awsScreenshots.map(ss => `
            <div class="screenshot">
                <img src="${ss.data}" alt="${ss.name}">
                <div class="screenshot-caption">${ss.name}</div>
            </div>
            `).join('')}
            ` : ''}
        </div>

        <div class="card">
            <h2>Azure E2E Results</h2>
            ${azureEvidence ? `
            <h3>Provisioning</h3>
            <table>
                <tr><th>VM ID</th><td><code>${azureEvidence.provisioning?.resources?.vm_id || 'N/A'}</code></td></tr>
                <tr><th>Public IP</th><td><code>${azureEvidence.provisioning?.resources?.public_ip || 'N/A'}</code></td></tr>
                <tr><th>Location</th><td>${azureEvidence.provisioning?.resources?.location || 'canadacentral'}</td></tr>
                <tr><th>Provisioning Status</th><td>${statusBadge(azureEvidence.provisioning?.status)}</td></tr>
            </table>
            ` : '<p>No Azure provisioning evidence available.</p>'}
            
            ${azureAcceptance ? `
            <h3>Document Verification</h3>
            <table class="documents-table">
                <thead>
                    <tr><th>Company</th><th>Year</th><th>Verified</th><th>SHA256</th></tr>
                </thead>
                <tbody>
                    ${(azureAcceptance.documents || []).map(doc => `
                    <tr>
                        <td><strong>${doc.company}</strong></td>
                        <td>${doc.year}</td>
                        <td>${doc.verified ? '<span class="success">✓</span>' : '<span class="failure">✗</span>'}</td>
                        <td><code>${doc.sha256?.substring(0, 16)}...</code></td>
                    </tr>
                    `).join('')}
                </tbody>
            </table>
            
            <h3>Collections</h3>
            <table>
                <thead><tr><th>Collection</th><th>Documents</th><th>Status</th></tr></thead>
                <tbody>
                    ${Object.entries(azureAcceptance.collections || {}).map(([key, col]) => `
                    <tr>
                        <td><strong>${col.name}</strong></td>
                        <td>${col.documents_uploaded}</td>
                        <td>${col.status}</td>
                    </tr>
                    `).join('')}
                </tbody>
            </table>
            ` : '<p>No Azure acceptance results available.</p>'}
            
            ${azureScreenshots.length > 0 ? `
            <h3>Screenshots</h3>
            ${azureScreenshots.map(ss => `
            <div class="screenshot">
                <img src="${ss.data}" alt="${ss.name}">
                <div class="screenshot-caption">${ss.name}</div>
            </div>
            `).join('')}
            ` : ''}
        </div>

        <div class="card">
            <h2>Teardown Verification</h2>
            <p>Both AWS and Azure E2E jobs verify complete resource cleanup after tests complete.</p>
            <table>
                <thead><tr><th>Provider</th><th>Resources Checked</th><th>Status</th></tr></thead>
                <tbody>
                    <tr>
                        <td><strong>AWS</strong></td>
                        <td>EC2 instances, VPCs, Security Groups, Subnets</td>
                        <td>${AWS_STATUS === 'success' ? '<span class="success">✓ Verified clean</span>' : '<span class="warning">Pending</span>'}</td>
                    </tr>
                    <tr>
                        <td><strong>Azure</strong></td>
                        <td>VMs, NICs, VNets, NSGs, Public IPs</td>
                        <td>${AZURE_STATUS === 'success' ? '<span class="success">✓ Verified clean</span>' : '<span class="warning">Pending</span>'}</td>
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
            <p>Generated at ${GENERATED_AT} | Run ID: ${RUN_ID} | Commit: ${GITHUB_SHA.substring(0, 12)}</p>
        </div>
    </div>
</body>
</html>`;

// Ensure output directory exists
fs.mkdirSync('evidence', { recursive: true });

// Write HTML file
const outputPath = 'evidence/evidence-locker.html';
fs.writeFileSync(outputPath, html);

console.log(`Evidence locker generated: ${outputPath}`);
console.log(`  AWS Status: ${AWS_STATUS}`);
console.log(`  Azure Status: ${AZURE_STATUS}`);
console.log(`  Run ID: ${RUN_ID}`);
console.log(`  Generated at: ${GENERATED_AT}`);
