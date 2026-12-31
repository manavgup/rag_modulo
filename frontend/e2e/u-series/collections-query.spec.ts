import { test, expect } from '@playwright/test';

test('U16 collections page lists live backend collections', async ({ page }) => {
  await page.goto('/collections');
  await expect(page.getByRole('heading', { name: 'My Collections' })).toBeVisible({ timeout: 15000 });
  await expect(page.getByText('U-Series Atlas 2')).toBeVisible({ timeout: 15000 });
});
