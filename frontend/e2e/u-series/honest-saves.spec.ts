import { test, expect } from '@playwright/test';

test('U14 profile and system saves are disabled and labeled', async ({ page }) => {
  await page.goto('/profile');
  await expect(page.getByRole('button', { name: 'Edit (not saved)' })).toBeDisabled({ timeout: 15000 });
  await expect(page.getByText('John Doe')).toHaveCount(0);

  await page.goto('/admin');
  await expect(page.getByTestId('config-not-persisted')).toBeVisible({ timeout: 15000 });
  await expect(page.getByRole('button', { name: 'Save Configuration (not saved)' })).toBeDisabled();
});
