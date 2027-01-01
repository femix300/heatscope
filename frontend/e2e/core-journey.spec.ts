import { expect, test } from '@playwright/test';

test('register, draw an area, run a synthetic analysis, and raise a monitoring alert', async ({
  page,
}) => {
  const unique = Date.now();
  const email = `heatscope-e2e-${unique}@example.com`;
  const password = 'correct horse battery staple';

  await page.goto('/register');
  await page.getByLabel(/display name/i).fill('HeatScope E2E');
  await page.getByLabel(/^email$/i).fill(email);
  await page.getByLabel(/^password$/i).fill(password);
  await page.getByRole('button', { name: /create account/i }).click();

  await expect(page).toHaveURL(/\/login/);
  await expect(page.getByText(/account created/i)).toBeVisible();
  await page.getByLabel(/^email$/i).fill(email);
  await page.getByLabel(/^password$/i).fill(password);
  await page.getByRole('button', { name: /^log in$/i }).click();
  await expect(page.getByRole('heading', { name: /dashboard/i })).toBeVisible();

  await page.getByRole('link', { name: /^areas$/i }).click();
  await page
    .getByRole('link', { name: /new area|create area/i })
    .first()
    .click();
  await page.getByLabel(/^name$/i).fill(`E2E Ikeja area ${unique}`);

  const map = page.locator('.leaflet-container').first();
  await expect(map).toBeVisible();
  const box = await map.boundingBox();
  if (!box) {
    throw new Error('Area map did not render with a bounding box.');
  }
  const points: Array<[number, number]> = [
    [0.35, 0.35],
    [0.65, 0.35],
    [0.65, 0.65],
    [0.35, 0.65],
  ];
  for (const [x, y] of points) {
    await map.click({ position: { x: box.width * x, y: box.height * y } });
  }
  await expect(page.getByText(/4 vertices/i)).toBeVisible();
  const finish = page.getByRole('button', { name: /finish|close polygon/i });
  if (await finish.isVisible()) {
    await finish.click();
  }
  await page.getByRole('button', { name: /create area|save area/i }).click();
  await expect(page.getByText(`E2E Ikeja area ${unique}`)).toBeVisible();

  await page
    .getByRole('link', { name: /new analysis/i })
    .first()
    .click();
  await page.getByLabel(/analysis name|^name$/i).fill(`E2E synthetic analysis ${unique}`);
  await page.getByLabel(/^area$/i).selectOption({ label: `E2E Ikeja area ${unique}` });
  const syntheticRadio = page.getByLabel(/synthetic data/i);
  if (await syntheticRadio.isVisible()) {
    await syntheticRadio.check();
  } else {
    await page.getByLabel(/data mode/i).selectOption('synthetic');
  }
  await expect(page.getByText(/synthetic/i).first()).toBeVisible();
  await page.getByRole('button', { name: /submit analysis|run analysis|start analysis/i }).click();

  await expect(page).toHaveURL(/\/analyses\/[0-9a-f-]+/i);
  await expect(page.getByText(/succeeded/i).first()).toBeVisible({ timeout: 90_000 });
  await expect(page.getByText(/synthetic/i).first()).toBeVisible();
  await expect(page.getByRole('heading', { name: /statistics|results/i }).first()).toBeVisible();
  await expect(page.getByText(/area-weighted mean/i)).toBeVisible();
  await expect(page.getByRole('heading', { name: /provenance/i })).toBeVisible();
  await expect(page.getByText(/contains synthetic|synthetic data/i).first()).toBeVisible();
  await expect(page.locator('.leaflet-container').first()).toBeVisible();
  await expect(page.getByText(/low.*< ?30|low.*below 30/i)).toBeVisible();

  await page.getByRole('link', { name: /^monitoring/i }).click();
  await page
    .getByRole('link', { name: /new rule|create rule/i })
    .first()
    .click();
  await page.getByLabel(/^name$/i).fill(`E2E heat rule ${unique}`);
  await page.getByLabel(/^area$/i).selectOption({ label: `E2E Ikeja area ${unique}` });
  await page.getByLabel(/threshold/i).fill('-20');
  await page.getByLabel(/synthetic data/i).check();
  await page.getByRole('button', { name: /create rule|save rule/i }).click();

  await expect(page.getByText(`E2E heat rule ${unique}`)).toBeVisible();
  await page
    .getByRole('button', { name: new RegExp(`evaluate e2e heat rule ${unique} now`, 'i') })
    .click();
  await expect(page.getByText(/new alert was created/i)).toBeVisible({ timeout: 30_000 });
  await page.getByRole('button', { name: /view alerts/i }).click();
  await expect(page.getByText(/synthetic/i).first()).toBeVisible();
  await page.getByRole('button', { name: /mark alert .* as read/i }).click();
  await expect(page.getByText(/^read$/i).first()).toBeVisible();
});
