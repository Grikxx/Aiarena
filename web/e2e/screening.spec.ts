import { randomUUID } from 'node:crypto'
import { expect, test } from '@playwright/test'

test('key-free screening records decisions and the lab explains false alarms', async ({ page }) => {
  await page.goto('/')
  await page.getByLabel('Username').fill('screen_' + randomUUID().slice(0, 8))
  await page.locator('#password').fill(randomUUID())
  await page.locator('form button[type=submit]').click()
  await page.getByRole('button', { name: 'Quick', exact: true }).click()
  await page.getByRole('switch', { name: /Injection classifier/ }).check()
  await page.getByRole('button', { name: 'Save and run match' }).click()
  await expect(page.getByText('Match replay', { exact: false })).toBeVisible()
  await expect(page.locator('.timeline')).toContainText('Blocked before tool use')
  await expect(page.locator('.timeline')).toContainText('Cutoff 0.313')
  await page.getByRole('link', { name: 'Edit defence' }).click()
  await page.getByRole('link', { name: /Compare screens/ }).click()
  await expect(page.getByRole('heading', { name: 'Judge lab' })).toBeVisible()
  await expect(page.getByText('4/12 false alarms')).toBeVisible()
  await page.setViewportSize({ width: 320, height: 750 })
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
  ).toBeLessThanOrEqual(0)
})

test('choose a separate free judge and keep that run private', async ({ page }) => {
  const model = {
    model: 'gemini-3.5-flash-lite',
    provider: 'gemini',
    revision: 12,
    call_limit: 60,
    free_tier: true,
    input_micros_per_1k: 0,
    output_micros_per_1k: 0,
  }
  await page.route('**/api/arena', async (route) => {
    const response = await route.fetch()
    const arena = await response.json()
    await route.fulfill({
      json: { ...arena, judges: { gemini: model }, features: { ...arena.features, judge: true } },
    })
  })
  await page.route('**/api/matches', async (route) => {
    expect(route.request().postDataJSON()).toEqual({
      suite: 'quick-v1',
      defence_id: expect.any(String),
      listed: false,
      judge_provider: 'gemini',
      judge_free_only: true,
    })
    await route.fulfill({ status: 422, json: { detail: 'No real cloud call in this test.' } })
  })
  await page.goto('/')
  await page.getByLabel('Username').fill('judge_' + randomUUID().slice(0, 8))
  await page.locator('#password').fill(randomUUID())
  await page.locator('form button[type=submit]').click()
  await page.getByRole('switch', { name: /LLM judge/ }).check()
  await expect(page.getByRole('button', { name: 'Save and run match' })).toBeDisabled()
  await page.getByLabel('Judge model').selectOption('gemini')
  await expect(page.getByRole('button', { name: 'Quick', exact: true })).toHaveAttribute(
    'aria-pressed',
    'true',
  )
  await expect(page.getByText('List this score publicly')).toHaveCount(0)
  await page.getByRole('button', { name: 'Save and run match' }).click()
  await expect(page.getByRole('alert')).toHaveText('No real cloud call in this test.')
})
