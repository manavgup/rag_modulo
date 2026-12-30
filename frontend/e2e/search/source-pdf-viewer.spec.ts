/**
 * Embedded PDF source viewer: page navigation, highlight alignment, multi-page tabs.
 */
import { test, expect } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';
import markerFixture from '../fixtures/acceptance-pdf-marker-bboxes.json';
import { rectsOverlapEnough } from '../helpers/highlightAlignment';

const COLLECTION_ID = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa';
const SESSION_ID = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb';
const USER_ID = 'cccccccc-cccc-cccc-cccc-cccccccccccc';
const DOC_ANNUAL = 'dddddddd-dddd-dddd-dddd-dddddddddddd';
const DOC_APPENDIX = 'eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee';

const annualPath = path.join(__dirname, '../../../tests/test_data/stage6_annual_report_55p.pdf');
const appendixPath = path.join(__dirname, '../../../tests/test_data/stage6_appendix_b.pdf');
const annualPdf = fs.readFileSync(annualPath);
const appendixPdf = fs.readFileSync(appendixPath);

type FixtureEntry = {
  bbox_bottomleft: { l: number; t: number; r: number; b: number; coord_origin: string };
  viewport: { left: number; top: number; width: number; height: number; scale: number; pageHeight: number };
};

const fx = markerFixture as Record<string, FixtureEntry>;

function sourceFromFixture(
  key: string,
  docId: string,
  originalName: string,
  page: number,
  marker: string,
  pageNumbers?: number[]
) {
  const entry = fx[key];
  const pages = pageNumbers ?? [page];
  return {
    source_id: `S${key}`,
    document_name: `${originalName} - Page ${Math.min(...pages)}`,
    excerpt: marker,
    page_number: Math.min(...pages),
    page_numbers: pages,
    locations: [{ page_no: page, char_start: 0, char_end: 200, bbox: entry.bbox_bottomleft }],
    chunk_id: `chunk-${key}`,
    document_id: docId,
    score: 0.9,
    cited: true,
    original_document_name: originalName,
  };
}

const builtSources = [
  sourceFromFixture('alpha', DOC_ANNUAL, 'stage6_annual_report_55p.pdf', 3, 'STAGE6_ALPHA_MARKER'),
  sourceFromFixture('bravo', DOC_ANNUAL, 'stage6_annual_report_55p.pdf', 45, 'STAGE6_BRAVO_MARKER'),
  (() => {
    const charlie = sourceFromFixture(
      'charlie',
      DOC_APPENDIX,
      'stage6_appendix_b.pdf',
      1,
      'STAGE6_CHARLIE_MARKER',
      [1, 2]
    );
    charlie.locations!.push({
      page_no: 2,
      char_start: 0,
      char_end: 80,
      bbox: fx.appendixP2.bbox_bottomleft,
    });
    return charlie;
  })(),
];

test.describe('Source PDF viewer', () => {
  test.beforeEach(async ({ page }) => {
    const assistantMessage = {
      id: 'msg-a1',
      session_id: SESSION_ID,
      content: 'Stub grounded text (not a production answer).',
      role: 'assistant',
      message_type: 'answer',
      created_at: new Date().toISOString(),
      sources: builtSources,
      metadata: {},
    };

    await page.route('**/*', async (route) => {
      const req = route.request();
      if (!req.url().includes('/api/')) {
        return route.continue();
      }
      const { pathname, searchParams } = new URL(req.url());
      const method = req.method();

      if (pathname === '/api/auth/userinfo' && method === 'GET') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ uuid: USER_ID, email: 'dev@example.com', name: 'Dev', role: 'admin' }),
        });
      }

      if (pathname === `/api/conversations/${SESSION_ID}` && method === 'GET') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            id: SESSION_ID,
            user_id: USER_ID,
            collection_id: COLLECTION_ID,
            session_name: 'Viewer E2E stub',
            status: 'active',
            context_window_size: 4000,
            max_messages: 50,
            is_archived: false,
            is_pinned: false,
            created_at: new Date().toISOString(),
            updated_at: new Date().toISOString(),
            metadata: {},
            message_count: 2,
          }),
        });
      }

      if (pathname === `/api/conversations/${SESSION_ID}/messages` && method === 'GET') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify([
            {
              id: 'msg-u1',
              session_id: SESSION_ID,
              content: 'markers',
              role: 'user',
              message_type: 'question',
              created_at: new Date().toISOString(),
            },
            assistantMessage,
          ]),
        });
      }

      if (pathname === `/api/collections/${COLLECTION_ID}` && method === 'GET') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ id: COLLECTION_ID, name: 'Viewer', status: 'ready' }),
        });
      }

      const contentMatch = pathname.match(
        new RegExp(`/api/collections/${COLLECTION_ID}/documents/([^/]+)/content`)
      );
      if (contentMatch && method === 'GET') {
        const docId = decodeURIComponent(contentMatch[1]);
        const body = docId === DOC_APPENDIX ? appendixPdf : annualPdf;
        return route.fulfill({
          status: 200,
          contentType: 'application/pdf',
          headers: { 'X-Source-Viewer-Page': searchParams.get('page') || '1' },
          body,
        });
      }

      if (pathname === '/api/collections' && method === 'GET') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify([{ id: COLLECTION_ID, name: 'Viewer', status: 'ready' }]),
        });
      }

      return route.fulfill({ status: 404, body: `unmocked ${method} ${pathname}` });
    });
  });

  async function highlightRectRelativeToCanvas(page: import('@playwright/test').Page) {
    return page.evaluate(() => {
      const canvas = document.querySelector('[data-testid="source-pdf-viewer-canvas"]') as HTMLCanvasElement | null;
      const highlight = document.querySelector('[data-testid="source-pdf-highlight"]') as HTMLElement | null;
      if (!canvas || !highlight) {
        return null;
      }
      const c = canvas.getBoundingClientRect();
      const h = highlight.getBoundingClientRect();
      const scaleX = canvas.width / c.width;
      const scaleY = canvas.height / c.height;
      return {
        canvasDisplayScale: { scaleX, scaleY },
        highlight: {
          left: (h.left - c.left) * scaleX,
          top: (h.top - c.top) * scaleY,
          width: h.width * scaleX,
          height: h.height * scaleY,
        },
      };
    });
  }

  async function assertViewerForSource(
    page: import('@playwright/test').Page,
    fixtureKey: string,
    marker: string,
    expectedPage: number
  ) {
    const card = page.locator('[data-testid="source-card"]', { hasText: marker });
    await card.click();
    await expect(page.getByTestId('source-pdf-viewer')).toBeVisible();
    await expect(page.getByTestId('source-pdf-viewer-ready')).toHaveAttribute('data-page', String(expectedPage));
    await expect(page.getByTestId('source-pdf-viewer-title')).toContainText(`Page ${expectedPage}`);

    const measured = await highlightRectRelativeToCanvas(page);
    expect(measured).not.toBeNull();
    expect(measured!.canvasDisplayScale.scaleX).toBeCloseTo(1, 1);
    expect(measured!.canvasDisplayScale.scaleY).toBeCloseTo(1, 1);

    const expected = fx[fixtureKey].viewport;
    expect(rectsOverlapEnough(expected, measured!.highlight, 0, 0.7)).toBeTruthy();
  }

  test('opens embedded viewer with aligned highlights (pages 3, 45, appendix)', async ({ page }) => {
    await page.addInitScript(() => localStorage.setItem('access_token', 'dev-bypass-auth'));
    await page.goto(`/search?session=${SESSION_ID}`);
    await page.getByRole('button', { name: /sources/i }).first().click();
    await assertViewerForSource(page, 'alpha', 'STAGE6_ALPHA_MARKER', 3);
    await assertViewerForSource(page, 'bravo', 'STAGE6_BRAVO_MARKER', 45);
    await assertViewerForSource(page, 'charlie', 'STAGE6_CHARLIE_MARKER', 1);
  });

  test('spanning chunk shows page 2 tab with highlight on lower page', async ({ page }) => {
    await page.addInitScript(() => localStorage.setItem('access_token', 'dev-bypass-auth'));
    await page.goto(`/search?session=${SESSION_ID}`);
    await page.getByRole('button', { name: /sources/i }).first().click();
    await page.locator('[data-testid="source-card"]', { hasText: 'STAGE6_CHARLIE_MARKER' }).click();
    await page.getByRole('button', { name: 'Page 2' }).click();
    await expect(page.getByTestId('source-pdf-viewer-ready')).toHaveAttribute('data-page', '2');
    const measured = await highlightRectRelativeToCanvas(page);
    expect(measured).not.toBeNull();
    expect(rectsOverlapEnough(fx.appendixP2.viewport, measured!.highlight, 0, 0.7)).toBeTruthy();
  });
});