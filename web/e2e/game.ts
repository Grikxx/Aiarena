import { expect, type Page } from '@playwright/test'
import { randomUUID } from 'node:crypto'

export async function player(page: Page) {
  const name = 'game_' + randomUUID().slice(0, 8)
  await page.goto('/')
  await page.getByLabel('Username').fill(name)
  await page.locator('#password').fill(randomUUID())
  await page.locator('form button[type=submit]').click()
  await expect(page.getByRole('heading', { name: 'Defence editor' })).toBeVisible()
  return name
}

export async function fits(page: Page) {
  for (const width of [320, 375, 560, 790, 791, 950, 951, 1001, 1366]) {
    await page.setViewportSize({ width, height: 820 })
    const overflow = await page
      .locator('html,nav,.panel,.panel .row')
      .evaluateAll((rows) =>
        rows
          .filter((row) => row.scrollWidth > row.clientWidth + 1)
          .map((row) => row.className || row.tagName),
      )
    expect(overflow, 'overflow at ' + width).toEqual([])
  }
}
