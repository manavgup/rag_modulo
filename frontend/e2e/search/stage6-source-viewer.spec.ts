/**
 * Stage 6: embedded PDF viewer opens on source click with page + highlight (stubbed API, real pdf.js).
 */
import { test, expect } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';

const COLLECTION_ID = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa';
const SESSION_ID = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb';
const USER_ID = 'cccccccc-cccc-cccc-cccc-cccccccccccc';
const DOC_ANNUAL = 'dddddddd-dddd-dddd-dddd-dddddddddddd';
const DOC_APPENDIX = 'eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee';

const annualPdf = fs.readFileSync(
  path.join(__dirname, '../../../tests/test_data/stage6_annual_report_55p.pdf')
);
const appendixPdf = fs.readFileSync(
  path.join(__dirname, '../../../tests/test_data/stage6_appendix_b.pdf')
);

const sources = [
  {
    document_name: `annual.pdf - Page 3`,
    content: 'STAGE6_ALPHA_MARKER Operational overview',
    metadata: {
      score: 0.91,
      page_number: 3,
      document_id: DOC_ANNUAL,
      original_document_name: 'stage6_annual_report_55p.pdf',
      page_numbers: [3],
      locations: [
        {
          page_no: 3,
          char_start: 0,
          char_end: 80,
          bbox: { l: 31, t: 780, r: 560, b: 740, coord_origin: 'BOTTOMLEFT' },
        },
      ],
    },
  },
  {
    document_name: `annual.pdf - Page 45`,
    content: 'STAGE6_BRAVO_MARKER Revenue recognition',
    metadata: {
      score: 0.88,
      page_number: 45,
      document_id: DOC_ANNUAL,
      original_document_name: 'stage6_annual_report_55p.pdf',
      page_numbers: [45],
      locations: [
        {
          page_no: 45,
          char_start: 0,
          char_end: 80,
          bbox: { l: 31, t: 780, r: 560, b: 740, coord_origin: 'BOTTOMLEFT' },
        },
      ],
    },
  },
  {
    document_name: `appendix_b.pdf - Page 1`,
    content: 'STAGE6_CHARLIE_MARKER Regulatory risk',
    metadata: {
      score: 0.85,
      page_number: 1,
      document_id: DOC_APPENDIX,
      original_document_name: 'stage6_appendix_b.pdf',
      page_numbers: [1],
      locations: [
        {
          page_no: 1,
          char_start: 0,
          char_end: 80,
          bbox: { l: 31, t: 780, r: 560, b: 740, coord_origin: 'BOTTOMLEFT' },
        },
      ],
    },
  },
];

test.describe('Stage 6 source PDF viewer', () => {
  test.beforeEach(async ({ page }) => {
    const assistantMessage = {
      id: 'msg-a1',
      session_id: SESSION_ID,
      content: 'Stub grounded text (not a production answer).',
      role: 'assistant',
      message_type: 'answer',
      created_at: new Date().toISOString(),
      sources,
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
            session_name: 'Stage6 stub',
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
          body: JSON.stringify({ id: COLLECTION_ID, name: 'Stage6', status: 'ready' }),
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
          body: JSON.stringify([{ id: COLLECTION_ID, name: 'Stage6', status: 'ready' }]),
        });
      }

      return route.fulfill({ status: 404, body: `unmocked ${method} ${pathname}` });
    });
  });

  async function assertViewerForSource(page: import('@playwright/test').Page, marker: string, expectedPage: number) {
    const card = page.locator('[data-testid="source-card"]', { hasText: marker });
    await card.click();
    const viewer = page.getByTestId('source-pdf-viewer');
    await expect(viewer).toBeVisible();
    await expect(page.getByTestId('source-pdf-viewer-ready')).toHaveAttribute('data-page', String(expectedPage));
    await expect(page.getByTestId('source-pdf-viewer-title')).toContainText(`Page ${expectedPage}`);
    const canvas = page.getByTestId('source-pdf-viewer-canvas');
    const canvasBox = await canvas.boundingBox();
    expect(canvasBox?.width ?? 0).toBeGreaterThan(80);
    expect(canvasBox?.height ?? 0).toBeGreaterThan(80);
    const highlight = page.getByTestId('source-pdf-highlight').first();
    await expect(highlight).toBeVisible();
    const hbox = await highlight.boundingBox();
    expect(hbox?.width ?? 0).toBeGreaterThan(2);
    expect(hbox?.height ?? 0).toBeGreaterThan(2);
  }

  test('opens embedded viewer with canvas and highlight for each source', async ({ page }) => {
    await page.addInitScript(() => localStorage.setItem('access_token', 'dev-bypass-auth'));
    await page.goto(`/search?session=${SESSION_ID}`);
    await page.getByRole('button', { name: /sources/i }).first().click();
    await assertViewerForSource(page, 'STAGE6_ALPHA_MARKER', 3);
    await assertViewerForSource(page, 'STAGE6_BRAVO_MARKER', 45);
    await assertViewerForSource(page, 'STAGE6_CHARLIE_MARKER', 1);
  });
});