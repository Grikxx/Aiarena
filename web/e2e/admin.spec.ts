import { expect, test, type Page } from '@playwright/test'
import { randomUUID } from 'node:crypto'
import { providerNames, type Service, type Settings } from '../src/types'

async function setup(page: Page) {
  const services = Object.fromEntries(
    Object.keys(providerNames).map((provider) => [
      provider,
      {
        provider,
        free_tier: false,
        revision: 0,
        enabled: false,
        share: false,
        key_saved: false,
        environment: false,
        defender: null,
        judge: null,
      },
    ]),
  ) as Settings['services']
  const data: Settings = {
    free_models: {
      gemini: ['gemini-3.5-flash-lite', 'gemini-3.1-flash-lite', 'gemini-2.5-flash-lite'],
      groq: ['openai/gpt-oss-20b'],
      openrouter: ['openrouter/free'],
    },
    services,
    revision: 0,
    spent_today_micros: 0,
    vault_ready: true,
    limits: { run_budget_micros: 0, daily_spend_micros: 0, model_call_limit: 60 },
  }
  await page.route('**/api/auth/me', (route) =>
    route.fulfill({
      json: { username: 'operator_example', id: randomUUID(), is_admin: true },
    }),
  )
  await page.route('**/api/admin', (route) => route.fulfill({ json: data }))
  await page.goto('/#admin')
  await expect(page.getByRole('link', { name: 'Admin' })).toHaveAttribute('aria-current', 'page')
  await expect(page.getByRole('heading', { name: 'Model settings' })).toBeVisible()
  return data
}

test('the admin link starts at sign-in and ordinary accounts cannot open the page', async ({
  page,
}) => {
  await page.goto('/#admin')
  const form = page.locator('form')
  await expect(form.getByRole('button', { name: 'Sign in' })).toBeVisible()
  await page.locator('.segment').getByText('Create account').click()
  await page.getByLabel('Username').fill('player_' + randomUUID().slice(0, 8))
  await page.locator('#password').fill(randomUUID())
  await form.getByRole('button', { name: 'Create account' }).click()
  await expect(page.getByRole('alert')).toContainText('Administrator access required')
  await expect(page.getByRole('link', { name: 'Admin' })).toHaveCount(0)
  expect((await page.request.get('/api/admin')).status()).toEqual(403)
})

test('admin shows both free options and converts fractional budgets to microdollars', async ({
  page,
}) => {
  const data = await setup(page)
  const form = page.locator('.spending')
  await expect(form).toContainText('Paid calls are off')
  await expect(page.locator('.providers')).toContainText('ollama list')
  await expect(page.getByLabel('Defender model ID')).toHaveAttribute('placeholder', 'qwen2.5:0.5b')
  await expect(page.getByRole('checkbox', { name: 'Judge' })).not.toBeChecked()
  await expect(page.locator('input[type=password]')).toHaveCount(0)
  let writes = 0
  await page.route('**/api/admin/limits', async (route) => {
    writes++
    const request = route.request()
    expect(request.method()).toBe('PUT')
    expect(request.headers()['x-aiarena-request']).toBe('1')
    const { limits, revision } = request.postDataJSON()
    expect(revision).toBe(0)
    expect(limits).toEqual({
      run_budget_micros: 1001,
      daily_spend_micros: 1250000,
      model_call_limit: 15,
    })
    data.limits = limits
    data.revision++
    await route.fulfill({ status: 204 })
  })
  const budget = form.getByRole('textbox', { name: 'Per match · USD' })
  await budget.fill('0.0000001')
  await form.getByRole('button', { name: 'Save limits' }).click()
  await expect(form.getByRole('alert')).toContainText('six decimal places')
  expect(writes).toBe(0)
  await budget.fill('.001001')
  await form.getByLabel('Per day').fill('1.25')
  await form.getByLabel('Model calls per match').fill('15')
  await form.getByRole('button', { name: 'Save limits' }).click()
  await expect(form.getByRole('status')).toHaveText('Limits saved')
  await expect(form.locator('.daily-meter')).toContainText('$1.25')
  expect(writes).toBe(1)
})

test('a provider keeps credentials out of the page and saves each model independently', async ({
  page,
}) => {
  const data = await setup(page)
  const form = page.locator('.providers')
  const picker = page.getByRole('group', { name: 'Choose provider' })
  for (const name of Object.values(providerNames)) {
    await picker.getByRole('button', { name: new RegExp(name) }).click()
    await expect(form.getByRole('switch', { name: 'Enable ' + name })).not.toBeChecked()
  }
  await picker.getByRole('button', { name: /Gemini/ }).click()
  const key = page.getByLabel('Gemini API key')
  const marker = randomUUID()
  const requests: string[] = []
  await page.route('**/api/admin/providers/gemini', async (route) => {
    const request = route.request()
    const { options, revision, api_key } = request.postDataJSON()
    const previous = data.services.gemini
    expect(revision).toBe(previous.revision)
    requests.push(request.method())
    if (request.method() === 'DELETE') {
      data.services.gemini = {
        ...previous,
        revision: revision + 1,
        enabled: false,
        key_saved: false,
        defender: null,
        judge: null,
      }
    } else {
      expect(Boolean(api_key)).toBe(revision === 0)
      expect(options.defender).toEqual({
        model: 'test-model',
        input_micros_per_1k: 125,
        output_micros_per_1k: 750,
      })
      expect(options.judge).toEqual({
        model: 'second-model',
        input_micros_per_1k: 1,
        output_micros_per_1k: 1000,
      })
      expect(options.share).toBe(revision !== 0)
      data.services.gemini = {
        ...previous,
        ...options,
        key_saved: true,
        revision: revision + 1,
      } as Service
    }
    await route.fulfill({ status: 204 })
  })
  await form.getByRole('switch', { name: 'Enable Gemini' }).check()
  await expect(key).toHaveAttribute('type', 'password')
  await key.fill(marker)
  await form.getByLabel('Defender model ID').fill('test-model')
  await form.getByRole('checkbox', { name: 'Judge' }).check()
  await form.getByLabel('Judge model ID').fill('second-model')
  const roles = form.locator('.role-fields')
  await roles.nth(0).getByLabel('Input / 1M').fill('.125')
  await roles.nth(0).getByLabel('Output / 1M').fill('0.75')
  await roles.nth(1).getByLabel('Input / 1M').fill('0.001')
  await roles.nth(1).getByLabel('Output / 1M').fill('1')
  for (const width of [1366, 951, 950, 791, 790, 375, 320]) {
    await page.setViewportSize({ width, height: 810 })
    const overflow = await page
      .locator('html,nav,.admin section,.admin fieldset')
      .evaluateAll((rows) =>
        rows.filter((row) => row.scrollWidth > row.clientWidth).map((row) => row.tagName),
      )
    expect(overflow).toEqual([])
  }
  await form.getByRole('button', { name: 'Save provider' }).click()
  await expect(form.getByText('Key saved')).toBeVisible()
  await expect(key).toHaveValue('')
  await expect(form.locator('.model-note')).toContainText('$0.002432')
  await expect(picker).toContainText('Admin only')
  await expect(page.locator('body')).not.toContainText(marker)
  expect(await page.evaluate(() => JSON.stringify([localStorage, sessionStorage]))).not.toContain(
    marker,
  )
  await form.getByRole('switch', { name: /Share with all/ }).check()
  await form.getByRole('button', { name: 'Save provider' }).click()
  await expect(picker).toContainText('Shared')
  page.once('dialog', (dialog) => dialog.accept())
  await form.getByRole('button', { name: 'Remove settings' }).click()
  await expect(form.getByText('Key saved')).toHaveCount(0)
  await expect(form.getByRole('switch', { name: 'Enable Gemini' })).not.toBeChecked()
  expect(requests).toEqual(['PUT', 'PUT', 'DELETE'])
})

test('Gemini free tier offers approved IDs, drops prices and keeps the saved key', async ({
  page,
}) => {
  const data = await setup(page)
  data.services.gemini.key_saved = true
  const form = page.locator('.providers')
  const gemini = form.locator('.provider-picker').getByRole('button', { name: /Gemini/ })
  await page.reload()
  await gemini.click()
  await form.getByRole('switch', { name: 'Enable Gemini' }).check()
  await form.getByRole('checkbox', { name: 'Use Gemini Free Tier' }).check()
  await expect(form.getByLabel('Input / 1M')).toHaveCount(0)
  const defender = form.getByLabel('Defender model ID')
  await expect(defender).toHaveValue('gemini-3.5-flash-lite')
  await defender.selectOption('gemini-2.5-flash-lite')
  await form.getByRole('switch', { name: /Share with all/ }).check()
  await page.route('**/api/admin/providers/gemini', async (route) => {
    const body = route.request().postDataJSON()
    expect(body).toEqual({
      revision: 0,
      options: {
        enabled: true,
        share: true,
        free_tier: true,
        judge: null,
        defender: {
          model: 'gemini-2.5-flash-lite',
          input_micros_per_1k: 0,
          output_micros_per_1k: 0,
        },
      },
    })
    data.services.gemini = { ...data.services.gemini, ...body.options, revision: 1 }
    await route.fulfill({ status: 204 })
  })
  await form.getByRole('button', { name: 'Save provider' }).click()
  await expect(gemini).toContainText('Shared · Free')
  await expect(defender).toHaveValue('gemini-2.5-flash-lite')
  await expect(form.getByLabel('Gemini API key')).toHaveValue('')
})

test('administrator edits attempts and limits a model to a chosen player', async ({ page }) => {
  const data = await setup(page)
  const player = {
    id: randomUUID(),
    username: 'player_with_long_name_123456',
    used: 5,
    remaining: 25,
    plays: 7,
    created_at: new Date().toISOString(),
    last_play: null,
    is_admin: false,
  }
  await page.route('**/api/admin/players?*', (route) =>
    route.fulfill({
      json: { day: '2026-12-21', players: [player], total: 1, found: 1, daily_quota: 30 },
    }),
  )
  await page.route('**/changes', (route) => route.fulfill({ json: [] }))
  await page.route('**/attempts', (route) => {
    expect(route.request().postDataJSON()).toEqual({
      day: '2026-12-21',
      expected: 25,
      remaining: 24,
    })
    player.remaining = 24
    return route.fulfill({ json: { remaining: 24 } })
  })
  await page.getByRole('link', { name: 'Players' }).click()
  await page.getByRole('button', { name: /Edit attempts for/ }).click()
  await page.setViewportSize({ width: 320, height: 780 })
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
  ).toBeLessThanOrEqual(0)
  await page.getByRole('button', { name: 'Subtract one' }).click()
  await page.getByRole('button', { name: 'Save attempts' }).click()
  await expect(page.getByText('24 left', { exact: true })).toBeVisible()
  await page.getByRole('link', { name: 'Models' }).click()
  await page.getByRole('switch', { name: 'Enable Ollama' }).check()
  await page.getByLabel('Defender model ID').fill('small:1b')
  await page.getByRole('button', { name: /Share with specific players/ }).click()
  await page.getByRole('checkbox', { name: player.username }).check()
  await expect(page.getByRole('button', { name: 'Remove ' + player.username })).toBeVisible()
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
  ).toBeLessThanOrEqual(0)
  await page.route('**/api/admin/providers/local', (route) => {
    const { options } = route.request().postDataJSON()
    expect(options.shared_with).toEqual([player.username])
    expect(options.share).toBe(false)
    data.services.local = { ...data.services.local, ...options, revision: 1 }
    return route.fulfill({ status: 204 })
  })
  await page.getByRole('button', { name: 'Save provider' }).click()
  await expect(page.getByText('1 selected')).toBeVisible()
})
