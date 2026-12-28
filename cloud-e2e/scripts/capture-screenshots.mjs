#!/usr/bin/env node
/**
 * Capture browser screenshots of the deployed RAG Modulo UI.
 * Requires Playwright chromium and a reachable APP_BASE_URL.
 */
import { chromium } from 'playwright';
import fs from 'fs';
import path from 'path';

const baseUrl = process.env.APP_BASE_URL || 'http://localhost:3000';
const outDir = process.env.SCREENSHOTS_DIR || path.join(process.cwd(), 'screenshots');
const authToken = process.env.AUTH_TOKEN || 'dev-bypass-auth';

fs.mkdirSync(outDir, { recursive: true });

const pagesToCapture = [
  { name: '01-home', path: '/' },
  { name: '02-collections', path: '/collections' },
  { name: '03-search', path: '/search' },
  { name: '04-collections-ibm', path: '/collections' },
];

async function main() {
  const browser = await chromium.launch({
    headless: true,
    args: ['--no-sandbox', '--disable-dev-shm-usage'],
  });

  const context = await browser.newContext({
    viewport: { width: 1440, height: 900 },
    ignoreHTTPSErrors: true,
  });

  await context.addInitScript((token) => {
    localStorage.setItem('access_token', token);
    localStorage.setItem('token', token);
    localStorage.setItem('mock_auth_enabled', 'true');
  }, authToken);

  const page = await context.newPage();
  const captured = [];

  for (const target of pagesToCapture) {
    const url = `${baseUrl}${target.path}`;
    const fileName = `${target.name}.png`;
    const filePath = path.join(outDir, fileName);
    try {
      console.log(`Capturing ${url} -> ${fileName}`);
      await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 60000 });
      await page.waitForTimeout(2500);
      await page.screenshot({ path: filePath, fullPage: true });
      captured.push(fileName);
      console.log(`OK ${fileName}`);
    } catch (err) {
      console.error(`FAIL ${fileName}: ${err.message}`);
      try {
        await page.screenshot({ path: path.join(outDir, `${target.name}-error.png`), fullPage: true });
        captured.push(`${target.name}-error.png`);
      } catch {
        // ignore secondary screenshot failures
      }
    }
  }

  // Attempt a search interaction if the search page is available
  try {
    console.log('Capturing search interaction...');
    await page.goto(`${baseUrl}/search`, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.waitForTimeout(1500);
    const input = page.locator('textarea, input[type="search"], input[type="text"]').first();
    if (await input.count()) {
      await input.fill("What was IBM's total revenue for 2024?");
      const button = page.locator('button:has-text("Search"), button[type="submit"]').first();
      if (await button.count()) {
        await button.click();
        await page.waitForTimeout(5000);
      }
    }
    const searchResultPath = path.join(outDir, '05-search-query.png');
    await page.screenshot({ path: searchResultPath, fullPage: true });
    captured.push('05-search-query.png');
    console.log('OK 05-search-query.png');
  } catch (err) {
    console.error(`Search interaction screenshot failed: ${err.message}`);
  }

  await browser.close();

  const result = { success: captured.length > 0, screenshots: captured, count: captured.length };
  fs.writeFileSync(path.join(outDir, 'screenshots.json'), JSON.stringify(result, null, 2));
  console.log(JSON.stringify(result));
  process.exit(captured.length > 0 ? 0 : 1);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
