#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';

const ART = '/opt/cursor/artifacts/stage-6';
const OUT = '/opt/cursor/artifacts/evidence-stage-6.html';

function b64(file) {
  return fs.readFileSync(path.join(ART, file)).toString('base64');
}

const transcript = fs.existsSync(path.join(ART, 'http-curl-transcript.txt'))
  ? fs.readFileSync(path.join(ART, 'http-curl-transcript.txt'), 'utf8')
  : '';
const meta = fs.existsSync(path.join(ART, 'evidence-meta.json'))
  ? JSON.parse(fs.readFileSync(path.join(ART, 'evidence-meta.json'), 'utf8'))
  : {};

const ci = JSON.parse(process.env.STAGE6_CI_JSON || '[]');

const img = (file, title) => `<figure><figcaption>${title}</figcaption><img alt="${title}" src="data:image/png;base64,${b64(file)}" style="max-width:100%;border:1px solid #ccc"/></figure>`;

const ciRows = ci
  .map(
    (r) =>
      `<tr><td><a href="${r.pr}">#${r.num}</a></td><td>${r.slice}</td><td><a href="${r.run}">${r.status}</a></td></tr>`
  )
  .join('\n');

const html = `<!DOCTYPE html><html><head><meta charset="utf-8"/><title>Stage 6 Evidence</title>
<style>body{font-family:system-ui,sans-serif;max-width:1100px;margin:2rem auto;padding:0 1rem}pre{background:#f4f4f4;padding:1rem;overflow:auto}h2{margin-top:2rem}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ddd;padding:.5rem}</style>
</head><body>
<h1>Stage 6 — Highlighted source viewer evidence</h1>
<p>Spec: in-chat embedded PDF viewer; per-source page scroll and bbox highlight; multi-document switching.</p>
<table><thead><tr><th>PR</th><th>Slice</th><th>CI</th></tr></thead><tbody>${ciRows}</tbody></table>

<h2>Acceptance (real app, 55-page PDF + appendix, Docling OCR off)</h2>
<p><strong>Note:</strong> Assistant reply text in this capture is a <em>placeholder</em> from the local LLM stub (it echoes question-generation style lines). That is not a production answer and is not part of Stage 6 acceptance.</p>
<p>Collection: <code>${meta.collection_id || 'n/a'}</code> — ingested on VM with Milvus/Postgres.</p>
<p>Screenshots below frame only the embedded <code>source-pdf-viewer</code> panel after canvas + highlight readiness.</p>
${img('acceptance-sources-list.png', 'Sources list (≥3 chunks: page 3, page 45, appendix)')}
${img('acceptance-click-page3.png', 'Click source α → embedded viewer page 3 + highlight')}
${img('acceptance-click-page45.png', 'Click source β → same annual PDF page 45 + highlight')}
${img('acceptance-click-appendix.png', 'Click source γ → appendix PDF page 1 + highlight (cross-document)')}

<h2>HTTP / curl transcripts</h2>
<pre>${transcript.replace(/</g, '&lt;')}</pre>

<h2>Milvus location sample</h2>
<pre>${fs.existsSync(path.join(ART, 'milvus-sample.txt')) ? fs.readFileSync(path.join(ART, 'milvus-sample.txt'), 'utf8') : '(see transcript section)'}</pre>

<h2>Supplementary (not product proof)</h2>
<p><code>source-viewer-page2-highlight.png</code> was an earlier standalone pdf.js fixture render only.</p>
</body></html>`;

fs.writeFileSync(OUT, html);
console.log('Wrote', OUT);