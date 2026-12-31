#!/usr/bin/env node
/**
 * Cloud E2E resource lifecycle inventory + Before/After SVG diagram.
 * Zero CDN deps — SVG is inlined into evidence-locker.html.
 */

"use strict";

const fs = require("fs");
const path = require("path");

const CATEGORY_ORDER = [
    "compute",
    "networking",
    "security",
    "storage",
    "public_ip",
    "iam",
    "other",
];

const CATEGORY_LABELS = {
    compute: "Compute",
    networking: "Networking",
    security: "Security / NSG",
    storage: "Storage / Disks",
    public_ip: "Public IP",
    iam: "IAM / Identity",
    other: "Other",
};

const TYPE_CATEGORIES = {
    // AWS
    aws_instance: "compute",
    aws_launch_template: "compute",
    aws_vpc: "networking",
    aws_subnet: "networking",
    aws_internet_gateway: "networking",
    aws_route_table: "networking",
    aws_route: "networking",
    aws_route_table_association: "networking",
    aws_nat_gateway: "networking",
    aws_network_interface: "networking",
    aws_security_group: "security",
    aws_vpc_security_group_ingress_rule: "security",
    aws_vpc_security_group_egress_rule: "security",
    aws_security_group_rule: "security",
    aws_ebs_volume: "storage",
    aws_ebs_snapshot: "storage",
    aws_eip: "public_ip",
    aws_eip_association: "public_ip",
    aws_key_pair: "iam",
    aws_iam_role: "iam",
    aws_iam_instance_profile: "iam",
    aws_iam_role_policy: "iam",
    aws_iam_role_policy_attachment: "iam",
    // Azure
    azurerm_linux_virtual_machine: "compute",
    azurerm_windows_virtual_machine: "compute",
    azurerm_virtual_machine: "compute",
    azurerm_virtual_network: "networking",
    azurerm_subnet: "networking",
    azurerm_network_interface: "networking",
    azurerm_subnet_network_security_group_association: "networking",
    azurerm_network_interface_security_group_association: "networking",
    azurerm_network_security_group: "security",
    azurerm_network_security_rule: "security",
    azurerm_managed_disk: "storage",
    azurerm_public_ip: "public_ip",
    azurerm_user_assigned_identity: "iam",
    // Shared / TLS identity material used as SSH keys
    tls_private_key: "iam",
};

const CARBON = {
    blue60: "#0f62fe",
    blue70: "#0043ce",
    blue80: "#001d6c",
    gray10: "#f4f4f4",
    gray20: "#e0e0e0",
    gray70: "#525252",
    gray100: "#161616",
    green50: "#24a148",
    green70: "#198038",
    red60: "#da1e28",
    white: "#ffffff",
    coolGray10: "#f2f4f8",
};

function escapeXml(text) {
    if (text === null || text === undefined) return "";
    return String(text)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&apos;");
}

function categorizeType(type) {
    if (!type) return "other";
    return TYPE_CATEGORIES[type] || "other";
}

function emptyCategoryCounts() {
    return Object.fromEntries(CATEGORY_ORDER.map((c) => [c, 0]));
}

function summarizeResources(resources) {
    const byCategory = emptyCategoryCounts();
    for (const r of resources) {
        const cat = r.category || "other";
        byCategory[cat] = (byCategory[cat] || 0) + 1;
    }
    return { total: resources.length, by_category: byCategory };
}

/**
 * Parse `terraform show -json` (or a slim inventory) into a structured before-teardown payload.
 */
function parseTerraformInventory(tfShow, options = {}) {
    const provider = String(options.provider || "unknown").toLowerCase();
    const region = options.region || (provider === "azure" ? "canadacentral" : "ca-central-1");
    const runId = options.run_id || "unknown";
    const capturedAt = options.captured_at || new Date().toISOString();

    const resources = [];
    const root = tfShow?.values?.root_module || tfShow?.root_module || null;
    const rawList = Array.isArray(tfShow?.resources)
        ? tfShow.resources
        : Array.isArray(root?.resources)
          ? root.resources
          : Array.isArray(tfShow?.resource_list)
            ? tfShow.resource_list
            : [];

    for (const item of rawList) {
        const mode = item.mode || "managed";
        if (mode !== "managed") continue;
        const type = item.type || "";
        const name = item.name || "";
        const address = item.address || (type && name ? `${type}.${name}` : type || "unknown");
        const values = item.values || {};
        const id = values.id || values.name || item.id || null;
        resources.push({
            address,
            type,
            name,
            category: categorizeType(type),
            id: id == null ? null : String(id),
        });
    }

    // Stable order: category then address
    resources.sort((a, b) => {
        const ca = CATEGORY_ORDER.indexOf(a.category);
        const cb = CATEGORY_ORDER.indexOf(b.category);
        if (ca !== cb) return ca - cb;
        return a.address.localeCompare(b.address);
    });

    const tfstate = {
        backend: options.tfstate_backend || (provider === "azure" ? "azurerm" : "s3"),
        location: options.tfstate_location || null,
        key: options.tfstate_key || null,
        shared_backend_preserved: true,
        note: "Shared backend bucket/storage account is preserved across runs; only the per-run state object is ephemeral.",
    };
    if (provider === "aws") {
        tfstate.bucket = options.tfstate_bucket || null;
    } else if (provider === "azure") {
        tfstate.storage_account = options.tfstate_storage_account || null;
        tfstate.container = options.tfstate_container || "tfstate";
        tfstate.resource_group = options.tfstate_resource_group || null;
    }

    return {
        schema_version: 1,
        phase: "before_teardown",
        provider,
        region,
        run_id: runId,
        captured_at: capturedAt,
        resources,
        summary: summarizeResources(resources),
        tfstate,
    };
}

/**
 * Build post-teardown lifecycle payload from verification JSON + destroy/tfstate outcomes.
 */
function parsePostTeardown(teardownJson, options = {}) {
    const provider = String(options.provider || "unknown").toLowerCase();
    const region = options.region || (provider === "azure" ? "canadacentral" : "ca-central-1");
    const runId = options.run_id || "unknown";
    const capturedAt = options.captured_at || new Date().toISOString();
    const destroyOutcome = options.destroy_outcome || teardownJson?.destroy_outcome || "unknown";

    const checks = Array.isArray(teardownJson?.checks) ? teardownJson.checks : [];
    const residualDetails = [];
    let residualCount = 0;
    for (const check of checks) {
        const residual = check.residual;
        const hasResidual = residual !== null && residual !== undefined && String(residual).trim() !== "";
        if (hasResidual) {
            const ids = String(residual)
                .trim()
                .split(/\s+/)
                .filter(Boolean);
            residualCount += ids.length;
            residualDetails.push({
                resource: check.resource || "unknown",
                residual: ids,
                count: ids.length,
            });
        } else {
            residualDetails.push({
                resource: check.resource || "unknown",
                residual: [],
                count: 0,
            });
        }
    }

    let teardownStatus = options.teardown_status || teardownJson?.status || null;
    if (!teardownStatus) {
        if (String(options.teardown_verified) === "true" && destroyOutcome === "success" && residualCount === 0) {
            teardownStatus = "verified_clean";
        } else if (residualCount > 0 || String(options.teardown_verified) === "false") {
            teardownStatus = "residual_resources_found";
        } else if (destroyOutcome === "failure" || destroyOutcome === "failed") {
            teardownStatus = "failed";
        } else {
            teardownStatus = "unknown";
        }
    }

    const tfstateDeleted =
        options.tfstate_deleted === true ||
        options.tfstate_deleted === "true" ||
        teardownJson?.tfstate?.deleted === true;

    const tfstate = {
        per_run_key: options.tfstate_key || teardownJson?.tfstate?.per_run_key || null,
        deleted: Boolean(tfstateDeleted),
        shared_backend: options.tfstate_shared_backend || teardownJson?.tfstate?.shared_backend || null,
        shared_backend_preserved: true,
        note: "Shared backend bucket/storage account is preserved; only the per-run tfstate object/blob is deleted.",
    };

    return {
        schema_version: 1,
        phase: "after_teardown",
        provider,
        region,
        run_id: runId,
        captured_at: capturedAt,
        destroy_outcome: destroyOutcome,
        teardown_status: teardownStatus,
        checked_at: teardownJson?.checked_at || capturedAt,
        residual_resources: {
            count: residualCount,
            checks: residualDetails,
        },
        tfstate,
        clean: teardownStatus === "verified_clean" && residualCount === 0 && destroyOutcome === "success",
    };
}

function truncateLabel(text, max = 28) {
    const s = String(text || "");
    if (s.length <= max) return s;
    return `${s.slice(0, max - 1)}…`;
}

function badgePill(x, y, text, fill, textFill = CARBON.white) {
    const label = String(text);
    const width = Math.max(72, 8 * label.length + 18);
    return `
      <g>
        <rect x="${x}" y="${y}" rx="3" ry="3" width="${width}" height="22" fill="${fill}"/>
        <text x="${x + width / 2}" y="${y + 15}" text-anchor="middle" font-family="IBM Plex Sans, Segoe UI, sans-serif" font-size="11" font-weight="600" fill="${textFill}">${escapeXml(label)}</text>
      </g>`;
}

/**
 * Render a self-contained inline SVG for one provider's before → after lifecycle.
 * Returns empty string when both sides are missing (legacy / skipped runs).
 */
function renderLifecycleSvg(before, after, options = {}) {
    if (!before && !after) return "";

    const provider = (before?.provider || after?.provider || options.provider || "cloud").toUpperCase();
    const region = before?.region || after?.region || options.region || "";
    const runId = before?.run_id || after?.run_id || options.run_id || "";
    const clean =
        after?.clean === true ||
        (after?.teardown_status === "verified_clean" &&
            (after?.residual_resources?.count || 0) === 0 &&
            after?.destroy_outcome === "success");
    const destroyFailed = after && ["failure", "failed"].includes(String(after.destroy_outcome || "").toLowerCase());
    const hasResiduals = (after?.residual_resources?.count || 0) > 0;
    const alert = Boolean(after) && (!clean || destroyFailed || hasResiduals);
    const accent = alert ? CARBON.red60 : CARBON.green70;

    const width = 980;
    const leftX = 24;
    const rightX = 520;
    const panelW = 436;
    const headerH = 64;
    const top = 86;

    // Prefer categories that were provisioned; fall back to residual-bearing categories.
    let rows = CATEGORY_ORDER.filter((c) => (before?.summary?.by_category?.[c] || 0) > 0);
    if (!rows.length && before?.resources?.length) {
        rows = [...new Set(before.resources.map((r) => r.category))];
    }
    if (!rows.length && after?.residual_resources?.checks?.length) {
        const residualCats = new Set();
        for (const chk of after.residual_resources.checks) {
            if (!(chk.count > 0)) continue;
            const name = String(chk.resource || "").toLowerCase();
            if (/instance|vm/.test(name)) residualCats.add("compute");
            else if (/vpc|vnet|nic|subnet|route|gateway/.test(name)) residualCats.add("networking");
            else if (/security|nsg/.test(name)) residualCats.add("security");
            else if (/volume|disk|ebs/.test(name)) residualCats.add("storage");
            else if (/public ip|eip/.test(name)) residualCats.add("public_ip");
            else if (/key pair|identity|iam/.test(name)) residualCats.add("iam");
            else residualCats.add("other");
        }
        rows = CATEGORY_ORDER.filter((c) => residualCats.has(c));
    }
    if (!rows.length) {
        rows = ["compute", "networking", "security", "iam"];
    }

    const rowH = 34;
    const nodeBlockH = Math.max(rows.length, 1) * rowH + 28;
    const tfstateBlockY = top + nodeBlockH + 24;
    const badgesY = tfstateBlockY + 78;
    const height = badgesY + 56;

    const beforeTotal = before?.summary?.total ?? before?.resources?.length ?? 0;
    const afterRemaining = after?.residual_resources?.count ?? null;

    let leftNodes = "";
    let rightNodes = "";
    rows.forEach((cat, i) => {
        const y = top + 18 + i * rowH;
        const count = before?.summary?.by_category?.[cat] ?? 0;
        const label = CATEGORY_LABELS[cat] || cat;
        leftNodes += `
          <rect x="${leftX + 16}" y="${y}" width="${panelW - 32}" height="28" rx="4" fill="${CARBON.coolGray10}" stroke="${CARBON.gray20}"/>
          <text x="${leftX + 28}" y="${y + 18}" font-family="IBM Plex Sans, Segoe UI, sans-serif" font-size="12" fill="${CARBON.gray100}">${escapeXml(label)}</text>
          <text x="${leftX + panelW - 28}" y="${y + 18}" text-anchor="end" font-family="IBM Plex Sans, Segoe UI, sans-serif" font-size="12" font-weight="700" fill="${CARBON.blue70}">${count}</text>`;

        // After: 0 remaining for that category unless residuals mention related resources
        const residualForCat = (after?.residual_resources?.checks || []).filter((chk) => {
            const name = String(chk.resource || "").toLowerCase();
            if (cat === "compute") return /instance|vm/.test(name);
            if (cat === "networking") return /vpc|vnet|nic|subnet|route|gateway/.test(name);
            if (cat === "security") return /security|nsg/.test(name);
            if (cat === "storage") return /volume|disk|ebs/.test(name);
            if (cat === "public_ip") return /public ip|eip/.test(name);
            if (cat === "iam") return /key pair|identity|iam/.test(name);
            return false;
        });
        const residualCount = residualForCat.reduce((sum, c) => sum + (c.count || 0), 0);
        const afterFill = residualCount > 0 ? "#fff1f1" : "#defbe6";
        const afterStroke = residualCount > 0 ? CARBON.red60 : CARBON.green50;
        const afterText = residualCount > 0 ? CARBON.red60 : CARBON.green70;
        const afterLabel = after ? (residualCount > 0 ? `${residualCount} remaining` : "0 remaining") : "n/a";
        rightNodes += `
          <rect x="${rightX + 16}" y="${y}" width="${panelW - 32}" height="28" rx="4" fill="${afterFill}" stroke="${afterStroke}"/>
          <text x="${rightX + 28}" y="${y + 18}" font-family="IBM Plex Sans, Segoe UI, sans-serif" font-size="12" fill="${CARBON.gray100}">${escapeXml(label)}</text>
          <text x="${rightX + panelW - 28}" y="${y + 18}" text-anchor="end" font-family="IBM Plex Sans, Segoe UI, sans-serif" font-size="12" font-weight="700" fill="${afterText}">${escapeXml(afterLabel)}</text>`;
    });

    const beforeTf = before?.tfstate || {};
    const afterTf = after?.tfstate || {};
    const beforeTfLabel = beforeTf.key || beforeTf.location || "per-run tfstate";
    const afterTfDeleted = after ? Boolean(afterTf.deleted) : false;
    const afterTfFill = !after ? CARBON.gray10 : afterTfDeleted ? "#defbe6" : "#fff1f1";
    const afterTfStroke = !after ? CARBON.gray20 : afterTfDeleted ? CARBON.green50 : CARBON.red60;

    const arrowY = top + nodeBlockH / 2;
    const statusTitle = !after
        ? "Lifecycle after-state not captured"
        : alert
          ? "Teardown incomplete / residuals detected"
          : "Verified clean teardown";

    const badges = [];
    if (after) {
        if (clean && !alert) {
            badges.push(badgePill(rightX + 16, badgesY, "0 remaining", CARBON.green70));
            badges.push(badgePill(rightX + 140, badgesY, afterTfDeleted ? "tfstate deleted" : "tfstate present", afterTfDeleted ? CARBON.green70 : CARBON.red60));
            badges.push(badgePill(rightX + 290, badgesY, "shared backend preserved", CARBON.blue60));
        } else {
            if (hasResiduals) {
                badges.push(badgePill(rightX + 16, badgesY, `${afterRemaining} residual`, CARBON.red60));
            }
            if (destroyFailed) {
                badges.push(badgePill(rightX + 150, badgesY, "destroy failed", CARBON.red60));
            }
            badges.push(
                badgePill(
                    rightX + (hasResiduals || destroyFailed ? 290 : 16),
                    badgesY,
                    afterTfDeleted ? "tfstate deleted" : "tfstate not deleted",
                    afterTfDeleted ? CARBON.green70 : CARBON.red60
                )
            );
            badges.push(badgePill(leftX + 16, badgesY, "shared backend preserved", CARBON.blue60));
        }
    } else {
        badges.push(badgePill(leftX + 16, badgesY, "after-state missing", CARBON.gray70));
    }

    return `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" role="img" aria-label="${escapeXml(provider)} resource lifecycle before and after teardown">
  <rect width="100%" height="100%" fill="${CARBON.white}"/>
  <text x="24" y="28" font-family="IBM Plex Sans, Segoe UI, sans-serif" font-size="16" font-weight="700" fill="${CARBON.gray100}">${escapeXml(provider)} Resource Lifecycle</text>
  <text x="24" y="48" font-family="IBM Plex Sans, Segoe UI, sans-serif" font-size="12" fill="${CARBON.gray70}">${escapeXml(region)}${runId ? ` · run ${escapeXml(runId)}` : ""} · ${escapeXml(statusTitle)}</text>

  <rect x="${leftX}" y="${top - 36}" width="${panelW}" height="${nodeBlockH + 48}" rx="8" fill="${CARBON.white}" stroke="${CARBON.blue60}" stroke-width="1.5"/>
  <rect x="${leftX}" y="${top - 36}" width="${panelW}" height="32" rx="8" fill="${CARBON.blue60}"/>
  <rect x="${leftX}" y="${top - 20}" width="${panelW}" height="16" fill="${CARBON.blue60}"/>
  <text x="${leftX + 16}" y="${top - 16}" font-family="IBM Plex Sans, Segoe UI, sans-serif" font-size="13" font-weight="700" fill="${CARBON.white}">Provisioned (Before Teardown)</text>
  <text x="${leftX + panelW - 16}" y="${top - 16}" text-anchor="end" font-family="IBM Plex Sans, Segoe UI, sans-serif" font-size="12" font-weight="600" fill="${CARBON.white}">${before ? `${beforeTotal} resources` : "not captured"}</text>
  ${before ? leftNodes : `<text x="${leftX + 24}" y="${top + 40}" font-family="IBM Plex Sans, Segoe UI, sans-serif" font-size="12" fill="${CARBON.gray70}">No pre-teardown inventory for this run.</text>`}

  <rect x="${rightX}" y="${top - 36}" width="${panelW}" height="${nodeBlockH + 48}" rx="8" fill="${CARBON.white}" stroke="${accent}" stroke-width="1.5"/>
  <rect x="${rightX}" y="${top - 36}" width="${panelW}" height="32" rx="8" fill="${accent}"/>
  <rect x="${rightX}" y="${top - 20}" width="${panelW}" height="16" fill="${accent}"/>
  <text x="${rightX + 16}" y="${top - 16}" font-family="IBM Plex Sans, Segoe UI, sans-serif" font-size="13" font-weight="700" fill="${CARBON.white}">Post-Teardown (After Teardown)</text>
  <text x="${rightX + panelW - 16}" y="${top - 16}" text-anchor="end" font-family="IBM Plex Sans, Segoe UI, sans-serif" font-size="12" font-weight="600" fill="${CARBON.white}">${after ? (alert ? "ALERT" : "CLEAN") : "n/a"}</text>
  ${after ? rightNodes : `<text x="${rightX + 24}" y="${top + 40}" font-family="IBM Plex Sans, Segoe UI, sans-serif" font-size="12" fill="${CARBON.gray70}">No post-teardown verification for this run.</text>`}

  <!-- Transition arrow -->
  <defs>
    <marker id="arrow-${escapeXml(provider.toLowerCase())}" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto">
      <path d="M0,0 L6,3 L0,6 Z" fill="${accent}"/>
    </marker>
  </defs>
  <line x1="${leftX + panelW + 8}" y1="${arrowY}" x2="${rightX - 8}" y2="${arrowY}" stroke="${accent}" stroke-width="2.5" marker-end="url(#arrow-${escapeXml(provider.toLowerCase())})"/>
  <text x="${(leftX + panelW + rightX) / 2}" y="${arrowY - 10}" text-anchor="middle" font-family="IBM Plex Sans, Segoe UI, sans-serif" font-size="11" font-weight="600" fill="${accent}">terraform destroy</text>

  <!-- tfstate blocks -->
  <rect x="${leftX}" y="${tfstateBlockY}" width="${panelW}" height="56" rx="6" fill="${CARBON.gray10}" stroke="${CARBON.gray20}"/>
  <text x="${leftX + 14}" y="${tfstateBlockY + 22}" font-family="IBM Plex Sans, Segoe UI, sans-serif" font-size="11" font-weight="700" fill="${CARBON.gray100}">Per-run tfstate</text>
  <text x="${leftX + 14}" y="${tfstateBlockY + 42}" font-family="ui-monospace, monospace" font-size="11" fill="${CARBON.gray70}">${escapeXml(truncateLabel(beforeTfLabel, 48))}</text>

  <rect x="${rightX}" y="${tfstateBlockY}" width="${panelW}" height="56" rx="6" fill="${afterTfFill}" stroke="${afterTfStroke}"/>
  <text x="${rightX + 14}" y="${tfstateBlockY + 22}" font-family="IBM Plex Sans, Segoe UI, sans-serif" font-size="11" font-weight="700" fill="${CARBON.gray100}">tfstate cleanup</text>
  <text x="${rightX + 14}" y="${tfstateBlockY + 42}" font-family="IBM Plex Sans, Segoe UI, sans-serif" font-size="11" fill="${CARBON.gray70}">${after ? (afterTfDeleted ? "deleted · shared backend preserved" : "NOT deleted · investigate") : "not captured"}</text>

  ${badges.join("\n")}
</svg>`;
}

function renderLifecycleFallbackTable(before, after) {
    if (!before && !after) return "";
    const byCategory = before?.summary?.by_category || {};
    const cats = CATEGORY_ORDER.filter((c) => (byCategory[c] || 0) > 0);
    if (!cats.length && before?.resources?.length) {
        for (const r of before.resources) {
            if (!cats.includes(r.category)) cats.push(r.category);
        }
    }
    if (!cats.length) {
        return "<p>No provisioned resources were recorded.</p>";
    }
    const rows = cats
        .map((cat) => {
            const label = CATEGORY_LABELS[cat] || cat;
            const count = byCategory[cat] ?? 0;
            const clean =
                after?.clean === true ||
                (after?.teardown_status === "verified_clean" && (after?.residual_resources?.count || 0) === 0);
            const afterCell = after ? (clean ? "0 remaining" : `${after?.residual_resources?.count || "?"} residual`) : "n/a";
            return `<tr><td>${escapeHtml(label)}</td><td>${escapeHtml(String(count))}</td><td>${escapeHtml(afterCell)}</td></tr>`;
        })
        .join("");
    return `<table class="grid lifecycle-table"><thead><tr><th>Category</th><th>Before</th><th>After</th></tr></thead><tbody>${rows}</tbody></table>`;
}

function escapeHtml(text) {
    if (text === null || text === undefined) return "";
    return String(text)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#039;");
}

function renderLifecycleSection(provider, before, after, options = {}) {
    const architecturePng = options.architecturePng || null;
    if (!before && !after) {
        return `<div class="alert alert-info" id="${escapeXml(provider)}-lifecycle"><strong>Lifecycle diagram:</strong> No before/after inventory was captured for this run (legacy or skipped provider).</div>`;
    }
    const providerUpper = String(provider || "cloud").toUpperCase();
    const svg = renderLifecycleSvg(before, after, { provider });
    const table = renderLifecycleFallbackTable(before, after);
  let html = `<div class="lifecycle-diagram" id="${escapeXml(provider)}-lifecycle" data-provider="${escapeXml(provider)}">
        <h3>Cloud Resource Architecture (Provisioned → Teardown)</h3>`;
    if (architecturePng) {
        html += `<div class="lifecycle-architecture">
        <img src="${architecturePng}" alt="${escapeXml(providerUpper)} provisioned architecture and post-teardown verification" loading="eager">
        </div>`;
        html += `<details class="lifecycle-fallback"><summary>Inventory diagram fallback</summary>`;
        if (svg) {
            html += `<div class="lifecycle-svg">${svg}</div>`;
        } else {
            html += table;
        }
        html += `</details>`;
    } else if (svg) {
        html += `<p class="lifecycle-note">Architecture rendering unavailable; showing inventory diagram fallback.</p>
        <div class="lifecycle-svg">${svg}</div>`;
    } else {
        html += `<p class="lifecycle-note">Architecture and SVG rendering unavailable; showing resource summary.</p>${table}`;
    }
    html += `</div>`;
    return html;
}

function loadJsonFile(filePath) {
    if (!filePath || !fs.existsSync(filePath)) return null;
    return JSON.parse(fs.readFileSync(filePath, "utf8"));
}

function writeJson(filePath, data) {
    fs.mkdirSync(path.dirname(filePath), { recursive: true });
    fs.writeFileSync(filePath, `${JSON.stringify(data, null, 2)}\n`);
}

function printUsage() {
    console.error(`Usage:
  node lifecycle-diagram.js inventory --provider <aws|azure> --input <terraform-show.json> --output <lifecycle-before.json> [options]
  node lifecycle-diagram.js after --provider <aws|azure> --teardown <teardown.json> --output <lifecycle-after.json> [options]
  node lifecycle-diagram.js svg --before <lifecycle-before.json> --after <lifecycle-after.json> [--output diagram.svg]`);
}

function parseArgs(argv) {
    const args = { _: [] };
    for (let i = 0; i < argv.length; i++) {
        const a = argv[i];
        if (a.startsWith("--")) {
            const key = a.slice(2).replace(/-/g, "_");
            const next = argv[i + 1];
            if (!next || next.startsWith("--")) {
                args[key] = true;
            } else {
                args[key] = next;
                i++;
            }
        } else {
            args._.push(a);
        }
    }
    return args;
}

function main(argv = process.argv.slice(2)) {
    const args = parseArgs(argv);
    const cmd = args._[0];
    if (!cmd) {
        printUsage();
        process.exit(2);
    }

    if (cmd === "inventory") {
        const input = loadJsonFile(args.input);
        if (!input) {
            console.error(`Missing terraform show JSON: ${args.input}`);
            process.exit(1);
        }
        const inventory = parseTerraformInventory(input, {
            provider: args.provider,
            region: args.region,
            run_id: args.run_id,
            captured_at: args.captured_at,
            tfstate_backend: args.tfstate_backend,
            tfstate_bucket: args.tfstate_bucket,
            tfstate_key: args.tfstate_key,
            tfstate_location: args.tfstate_location,
            tfstate_storage_account: args.tfstate_storage_account,
            tfstate_container: args.tfstate_container,
            tfstate_resource_group: args.tfstate_resource_group,
        });
        if (!args.output) {
            process.stdout.write(`${JSON.stringify(inventory, null, 2)}\n`);
        } else {
            writeJson(args.output, inventory);
            console.log(`Wrote ${args.output} (${inventory.summary.total} resources)`);
        }
        return inventory;
    }

    if (cmd === "after") {
        const teardown = loadJsonFile(args.teardown) || {};
        const after = parsePostTeardown(teardown, {
            provider: args.provider,
            region: args.region,
            run_id: args.run_id,
            captured_at: args.captured_at,
            destroy_outcome: args.destroy_outcome,
            teardown_verified: args.teardown_verified,
            teardown_status: args.teardown_status,
            tfstate_deleted: args.tfstate_deleted,
            tfstate_key: args.tfstate_key,
            tfstate_shared_backend: args.tfstate_shared_backend,
        });
        if (!args.output) {
            process.stdout.write(`${JSON.stringify(after, null, 2)}\n`);
        } else {
            writeJson(args.output, after);
            console.log(`Wrote ${args.output} (status=${after.teardown_status}, residual=${after.residual_resources.count})`);
        }
        return after;
    }

    if (cmd === "svg") {
        const before = loadJsonFile(args.before);
        const after = loadJsonFile(args.after);
        const svg = renderLifecycleSvg(before, after, { provider: args.provider });
        if (!svg) {
            console.error("No lifecycle data to render");
            process.exit(1);
        }
        if (args.output) {
            fs.writeFileSync(args.output, svg);
            console.log(`Wrote ${args.output}`);
        } else {
            process.stdout.write(svg);
        }
        return svg;
    }

    printUsage();
    process.exit(2);
}

module.exports = {
    CATEGORY_ORDER,
    CATEGORY_LABELS,
    TYPE_CATEGORIES,
    CARBON,
    categorizeType,
    parseTerraformInventory,
    parsePostTeardown,
    renderLifecycleSvg,
    renderLifecycleSection,
    renderLifecycleFallbackTable,
    main,
};

if (require.main === module) {
    main();
}
