import { test, expect } from '@playwright/test';

test('U10 search page still chats over REST and reloads history', async ({ page }) => {
  await page.goto('/search?collection=7b2390b1-cd7e-4a24-acce-2acd9aaab7e9');
  await expect(page.getByPlaceholder('Ask a question about your documents...')).toBeVisible({ timeout: 15000 });
  await page.getByPlaceholder('Ask a question about your documents...').fill('What was Atlas FY2025 net income?');
  await page.locator('form button[type="submit"]').click();
  await expect(page.getByText(/CAD 14 million/i).first()).toBeVisible({ timeout: 45000 });
  await expect(page).toHaveURL(/session=/);
  await page.reload();
  await expect(page.getByText(/CAD 14 million/i).first()).toBeVisible({ timeout: 20000 });
});
