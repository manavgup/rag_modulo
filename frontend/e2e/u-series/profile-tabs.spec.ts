import { test, expect } from '@playwright/test';

test('U13 profile tabs still switch in the running app', async ({ page }) => {
  await page.goto('/profile');
  await expect(page.getByRole('heading', { name: 'Profile Information' })).toBeVisible({ timeout: 15000 });
  await page.getByRole('main').getByRole('button', { name: 'Preferences', exact: true }).click();
  await expect(page.getByText('Display Settings')).toBeVisible();
  await page.getByRole('main').getByRole('button', { name: 'AI Preferences' }).click();
  await expect(page.getByText('Prompt Templates').first()).toBeVisible();
  await page.getByRole('main').getByRole('button', { name: 'Security' }).click();
  await expect(page.getByText('Two-Factor Authentication')).toBeVisible();
});
