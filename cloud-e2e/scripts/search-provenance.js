/**
 * Chunk provenance helpers for cloud E2E acceptance (retrieved vs prompt vs displayed).
 */

function hasAmount(text, amount) {
    const plain = amount.replaceAll(',', '');
    const exact = new RegExp(`(?<![\\d.,])(?:${amount}|${plain})(?!\\d|[.,]\\d)`);
    return exact.test(String(text));
}

function answerHasAmount(answer, amount) {
    if (hasAmount(answer, amount)) return true;
    const billions = Number(amount.replaceAll(',', '')) / 1000;
    const matches = String(answer).matchAll(/(\d{1,3}\.\d{1,3})\s*(?:billion|bn|B)\b/gi);
    for (const [, value] of matches) {
        const decimals = value.split('.')[1].length;
        if (Math.abs(Number(value) - billions) <= 0.5 * 10 ** -decimals + 1e-9) return true;
    }
    return false;
}

function provenanceFromResponse(data) {
    if (!data || typeof data !== 'object') return null;
    if (data.chunk_provenance) return data.chunk_provenance;
    if (data.metadata?.chunk_provenance) return data.metadata.chunk_provenance;
    return null;
}

function promptChunkSet(provenance) {
    const prompt = provenance?.prompt;
    if (!Array.isArray(prompt)) return new Set();
    return new Set(prompt.map((c) => c.chunk_id).filter(Boolean));
}

function retrievedChunkSet(provenance) {
    const retrieved = provenance?.retrieved || provenance?.ranked;
    if (!Array.isArray(retrieved)) return new Set();
    return new Set(retrieved.map((c) => c.chunk_id).filter(Boolean));
}

function displayedChunkSet(citations) {
    if (!Array.isArray(citations)) return new Set();
    return new Set(citations.map((c) => c.chunk_id).filter(Boolean));
}

function anyChunkContainsAmount(chunks, amount) {
    if (!Array.isArray(chunks)) return false;
    return chunks.some((c) => hasAmount(c.excerpt || '', amount));
}

function validatePrimarySearch(search) {
    const problems = [];
    const provenance = search.chunk_provenance;
    if (!provenance) {
        problems.push('missing chunk_provenance from API');
        return problems;
    }
    if (!Array.isArray(provenance.retrieved) || !provenance.retrieved.length) {
        problems.push('chunk_provenance.retrieved is empty');
    }
    if (!Array.isArray(provenance.prompt) || !provenance.prompt.length) {
        problems.push('chunk_provenance.prompt is empty');
    }
    if (!anyChunkContainsAmount(provenance.prompt, search.expected_amount)) {
        problems.push(`no prompt chunk contains ${search.expected_amount}`);
    }
    const promptIds = promptChunkSet(provenance);
    const displayed = displayedChunkSet(search.citations);
    const notInPrompt = [...displayed].filter((id) => !promptIds.has(id));
    if (notInPrompt.length) {
        problems.push(`${notInPrompt.length} displayed citation(s) were not in the LLM prompt`);
    }
    return problems;
}

function evaluateNegativeControl(result) {
    const problems = [];
    if (!result) problems.push('no negative control result');
    else {
        if (answerHasAmount(result.answer, result.expected_amount)) {
            problems.push(`negative control answer still contains ${result.expected_amount}`);
        }
        const prov = result.chunk_provenance;
        if (prov?.prompt?.length) {
            problems.push('negative control unexpectedly sent chunks to the model');
        }
    }
    return problems;
}

function evaluateAblation(result) {
    const problems = [];
    if (!result) {
        problems.push('no ablation result');
        return problems;
    }
    if (result.chunk_provenance?.prompt?.some((c) => c.chunk_id === result.excluded_chunk_id)) {
        problems.push('excluded chunk still present in prompt');
    }
    if (answerHasAmount(result.answer, result.expected_amount)) {
        result.ablation_leaked = true;
        problems.push(`ablation answer still contains ${result.expected_amount} (model may be using parametric knowledge)`);
    }
    return problems;
}

function annotateCitationRoles(search) {
    const promptIds = promptChunkSet(search.chunk_provenance);
    const retrievedIds = retrievedChunkSet(search.chunk_provenance);
    for (const c of search.citations || []) {
        const id = c.chunk_id;
        c.sent_to_model = promptIds.has(id);
        c.retrieved = retrievedIds.has(id);
        c.displayed_only = c.retrieved && !c.sent_to_model;
    }
}

function renderProvenanceTable(search, escapeHtml) {
    const prov = search.chunk_provenance;
    if (!prov) return '<p><em>No chunk provenance recorded.</em></p>';
    const rows = (prov.prompt || []).map((chunk, i) => {
        const figure = hasAmount(chunk.excerpt || '', search.expected_amount);
        return `<tr class="${figure ? 'supporting' : ''}">
            <td>${i + 1}</td>
            <td><code>${escapeHtml(chunk.chunk_id)}</code></td>
            <td>${escapeHtml(chunk.page_number)}</td>
            <td>${figure ? '<span class="success">✓</span>' : ''}</td>
            <td class="excerpt">${escapeHtml(chunk.excerpt || '')}</td>
        </tr>`;
    }).join('');
    const retrievedCount = (prov.retrieved || []).length;
    const rankedCount = (prov.ranked || []).length;
    const displayedLimit = prov.display_source_limit ?? 'n/a';
    return `<p><strong>Chunk pipeline:</strong> ${retrievedCount} retrieved${rankedCount ? ` → ${rankedCount} ranked` : ''} → <strong>${(prov.prompt || []).length} sent to model</strong> (UI shows up to ${escapeHtml(String(displayedLimit))} sources)</p>
        <table class="grid citations"><thead><tr><th>#</th><th>Prompt chunk</th><th>Page</th><th>Figure</th><th>Excerpt</th></tr></thead><tbody>${rows}</tbody></table>`;
}

module.exports = {
    hasAmount,
    answerHasAmount,
    provenanceFromResponse,
    promptChunkSet,
    retrievedChunkSet,
    displayedChunkSet,
    anyChunkContainsAmount,
    validatePrimarySearch,
    evaluateNegativeControl,
    evaluateAblation,
    annotateCitationRoles,
    renderProvenanceTable,
};