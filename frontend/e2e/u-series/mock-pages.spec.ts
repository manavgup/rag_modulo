import { test, expect } from '@playwright/test';

test.describe('U15 mock sidebar pages', () => {
  test('labels Agents, Workflows, and Analytics as prototypes', async ({ page }) => {
    await page.goto('/dashboard');
    await expect(page.getByRole('button', { name: 'Agents (Prototype)' })).toBeVisible({ timeout: 15000 });
    await expect(page.getByRole('button', { name: 'Workflows (Prototype)' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Analytics (Prototype)' })).toBeVisible();

    await page.getByRole('button', { name: 'Agents (Prototype)' }).click();
    await expect(page.getByTestId('prototype-banner')).toBeVisible();

    await page.getByRole('button', { name: 'Workflows (Prototype)' }).click();
    await expect(page.getByTestId('prototype-banner')).toBeVisible();

    await page.getByRole('button', { name: 'Analytics (Prototype)' }).click();
    await expect(page.getByTestId('prototype-banner')).toBeVisible();
  });
});
