/**
 * Smoke test: search chat UI with stubbed backend (no live API).
 * Verifies question submit, answer render, and citations accordion after #914 cleanup.
 */

import { test, expect } from '@playwright/test';
import path from 'path';

const COLLECTION_ID = '11111111-1111-1111-1111-111111111111';
const CONVERSATION_ID = '22222222-2222-2222-2222-222222222222';
const USER_ID = '33333333-3333-3333-3333-333333333333';

const screenshotPath = path.join(
  '/opt/cursor/artifacts',
  'pr914-search-citations-smoke.png',
);

test.describe('Search chat smoke (stubbed API)', () => {
  test.beforeEach(async ({ page }) => {
    const assistantPayload = {
      id: 'msg-assistant-1',
      session_id: CONVERSATION_ID,
      content: 'The capital of France is Paris.',
      role: 'assistant',
      message_type: 'answer',
      created_at: new Date().toISOString(),
      sources: [
        {
          document_name: 'geography.pdf',
          content: 'Paris is the capital of France.',
          metadata: { score: 0.92, page_number: 3 },
        },
      ],
      metadata: {
        search_metadata: {
          structured_answer: {
            citations: [
              {
                title: 'geography.pdf',
                excerpt: 'Paris is the capital of France.',
                page: 3,
                chunk_id: 'chunk-1',
                relevance_score: 0.92,
              },
            ],
          },
        },
      },
    };

    await page.route('**/*', async (route) => {
      const req = route.request();
      if (!req.url().includes('/api/')) {
        return route.continue();
      }

      const { pathname } = new URL(req.url());
      const method = req.method();

      if (pathname === '/api/auth/userinfo' && method === 'GET') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            sub: USER_ID,
            uuid: USER_ID,
            email: 'dev@example.com',
            name: 'Dev User',
            role: 'admin',
          }),
        });
      }

      if (pathname === '/api/collections' && method === 'GET') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify([
            {
              id: COLLECTION_ID,
              name: 'Smoke Test Collection',
              description: 'E2E stub',
              status: 'ready',
              files: [],
              created_at: new Date().toISOString(),
              updated_at: new Date().toISOString(),
            },
          ]),
        });
      }

      if (pathname === `/api/collections/${COLLECTION_ID}` && method === 'GET') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            id: COLLECTION_ID,
            name: 'Smoke Test Collection',
            description: 'E2E stub',
            status: 'ready',
            files: [],
          }),
        });
      }

      if (pathname === '/api/conversations' && method === 'GET') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify([]),
        });
      }

      if (pathname === '/api/conversations' && method === 'POST') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            id: CONVERSATION_ID,
            user_id: USER_ID,
            collection_id: COLLECTION_ID,
            session_name: 'Smoke chat',
            status: 'active',
            context_window_size: 4000,
            max_messages: 50,
            is_archived: false,
            is_pinned: false,
            created_at: new Date().toISOString(),
            updated_at: new Date().toISOString(),
            metadata: {},
            message_count: 0,
          }),
        });
      }

      if (pathname === `/api/conversations/${CONVERSATION_ID}/messages` && method === 'GET') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify([]),
        });
      }

      if (pathname === `/api/conversations/${CONVERSATION_ID}/messages` && method === 'POST') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify(assistantPayload),
        });
      }

      if (pathname === '/api/search' && method === 'POST') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            answer: assistantPayload.content,
            sources: assistantPayload.sources,
            metadata: assistantPayload.metadata,
            structured_answer: assistantPayload.metadata.search_metadata.structured_answer,
          }),
        });
      }

      return route.fulfill({ status: 404, body: `unmocked ${method} ${pathname}` });
    });
  });

  test('sends a question and opens citations accordion', async ({ page }) => {
    await page.goto('/collections');
    await expect(page.getByText('Smoke Test Collection')).toBeVisible({ timeout: 15000 });

    await page.getByTitle('Chat with collection').first().click();
    await expect(page).toHaveURL(/\/search/);

    await page.getByLabel('Enable Citations (Structured Output)').check();

    const input = page.getByPlaceholder('Ask a question about your documents...');
    await input.fill('What is the capital of France?');
    await page.locator('form button[type="submit"]').click();

    await expect(page.getByText('The capital of France is Paris.')).toBeVisible({ timeout: 20000 });
    await expect(page.getByText(/1 source/)).toBeVisible();

    await page.getByText(/1 source/).click();
    await expect(page.getByText('geography.pdf')).toBeVisible();
    await expect(page.getByText('Paris is the capital of France.')).toBeVisible();

    const citationFooter = page.getByText(/1 citation/);
    if (await citationFooter.isVisible()) {
      await citationFooter.click();
    }

    await page.screenshot({ path: screenshotPath, fullPage: true });
  });
});